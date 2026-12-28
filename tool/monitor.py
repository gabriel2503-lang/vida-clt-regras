"""Verificação diária das fontes oficiais.

Atualiza sozinho apenas as tabelas numéricas do INSS e do IRRF, quando a página é lida por inteiro e os
números passam nas provas de coerência. Todo o resto vira relatório para revisão humana (monitor-report.md).
"""
import datetime, hashlib, html, json, pathlib, re, sys, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / 'rules/rules.json'
STATE = ROOT / 'rules/watch.json'
INSS = 'https://www.gov.br/inss/pt-br/direitos-e-deveres/inscricao-e-contribuicao/tabela-de-contribuicao-mensal'
IRRF = 'https://www.gov.br/receitafederal/pt-br/assuntos/meu-imposto-de-renda/tabelas/{}'
WATCH = {
    'MTE, jornada e escala': 'https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/fim-da-escala-6-x-1',
}
V = r'R\$\s*([\d.]+,\d{2})'

def text(page):
    page = re.sub(r'(?s)<(script|style).*?</\1>', ' ', page)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', page)))

def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'rules-monitor'})
    with urllib.request.urlopen(req, timeout=40) as r:
        return text(r.read().decode('utf-8', 'ignore'))

def n(s):
    return float(s.replace('.', '').replace(',', '.'))

def parse_inss(t):
    year = int(re.search(r'COMPETÊNCIA JANEIRO DE (\d{4})', t, re.I).group(1))
    block = t[t.index('Trabalhador Avulso'):][:900]
    first = re.search(r'Até ' + V + r'\s*7,5\s*%', block)
    rest = re.findall(r'De ' + V + r' (?:a|até) ' + V + r'\s*(9|12|14)\s*%', block)
    assert first and [r[2] for r in rest] == ['9', '12', '14'], 'formato da tabela do INSS mudou'
    lows, tops = [n(r[0]) for r in rest], [n(first.group(1))] + [n(r[1]) for r in rest]
    assert all(abs(low - top - 0.01) < 0.001 for low, top in zip(lows, tops)), 'faixas do INSS descontínuas'
    act = re.search(r'PORTARIA INTERMINISTERIAL [^,]*?N[º°o]\s*(\d+)\s*,\s*de\s*\d{2}/\d{2}/(\d{4})', t, re.I)
    assert act and int(act.group(2)) in (year, year - 1), 'portaria do INSS não identificada'
    return year, f'Portaria Interministerial MPS/MF {act.group(1)}/{act.group(2)}', [
        [top, rate] for top, rate in zip(tops, [0.075, 0.09, 0.12, 0.14])]

def parse_irrf(t, year):
    assert re.search(f'A partir de janeiro de {year}', t, re.I), f'tabela não indica janeiro de {year}'
    block = t[t.index('Incidência Mensal'):t.index('Incidência Anual') if 'Incidência Anual' in t else None]
    exempt = n(re.search(r'Até ' + V, block).group(1))
    rows = re.findall(r'De ' + V + r' até ' + V + r'\s*([\d,]+)\s*%\s*' + V, block)[:3]
    top = re.search(r'Acima de ' + V + r'\s*27,5\s*%\s*' + V, block)
    assert len(rows) == 3 and top, 'formato da tabela do IRRF mudou'
    brackets = [[exempt, 0, 0]] + [[n(r[1]), round(n(r[2]) / 100, 4), n(r[3])] for r in rows] + [[None, 0.275, n(top.group(2))]]
    # A dedução de cada faixa decorre da anterior: prova de que os números foram lidos certos.
    for prev, cur in zip(brackets, brackets[1:]):
        assert abs(prev[2] + prev[0] * (cur[1] - prev[1]) - cur[2]) < 0.05, 'deduções do IRRF incoerentes'
    red = re.search(V + r'\s*-\s*\(\s*(0,\d+)\s*x', t)
    full = re.search(r'até ' + V + r' até ' + V + r' de modo', t)
    end = re.search(r'de ' + V + r' até ' + V + r' ' + V + r' - \(', t)
    assert red and full and end, 'redução do IRRF não identificada'
    reduction = {'full': n(full.group(1)), 'end': n(end.group(2)), 'max': n(full.group(2)),
                 'a': n(red.group(1)), 'b': n(red.group(2))}
    assert abs(reduction['a'] - reduction['b'] * reduction['end']) < 1, 'redução do IRRF incoerente'
    return {'brackets': brackets, 'dependent': n(re.search(r'por dependente:\s*' + V, t).group(1)),
            'simplified': n(re.search(r'desconto simplificado:\s*' + V, t).group(1)), 'reduction': reduction}

def upsert(rules, key, year, entry, changes, label):
    current = next((r for r in rules[key] if r['from'].startswith(str(year))), None)
    if current and all(current[k] == v for k, v in entry.items() if k not in ('source', 'url')):
        return False
    previous = max((r for r in rules[key] if r['from'][:4] < str(year)), key=lambda r: r['from'], default=current)
    if previous:  # salto grande demais indica leitura errada
        old, new = previous['brackets'][0][0], entry['brackets'][0][0]
        assert 0.9 <= new / old <= 1.3, f'{label}: variação fora do esperado'
    full = {'from': f'{year}-01-01', 'to': f'{year}-12-31', **entry}
    rules[key] = sorted([r for r in rules[key] if r is not current] + [full], key=lambda r: r['from'])
    changes.append(f'{label} {year} atualizada a partir da página oficial.')
    return True

def main():
    rules, changes, problems = json.loads(RULES.read_text()), [], []
    today = datetime.date.today()
    try:
        year, source, brackets = parse_inss(get(INSS))
        upsert(rules, 'inss', year, {'source': source, 'url': INSS, 'brackets': brackets}, changes, 'Tabela do INSS')
        # O teto da primeira faixa é o salário mínimo: confere ou registra o do ano.
        wage = next((w for w in rules['minimumWage'] if w['from'].startswith(str(year))), None)
        if wage is None:
            rules['minimumWage'].append({'from': f'{year}-01-01', 'value': brackets[0][0], 'source': source, 'url': INSS})
            changes.append(f'Salário mínimo {year} registrado pela tabela do INSS.')
        else:
            assert wage['value'] == brackets[0][0], 'salário mínimo diverge da 1ª faixa do INSS'
    except Exception as e:
        problems.append(f'INSS: {e}')
    for year in (today.year, today.year + 1):
        url = IRRF.format(year)
        try:
            entry = parse_irrf(get(url), year)
            entry.update(source=f'Receita Federal, tabelas {year}', url=url)
            upsert(rules, 'irrf', year, entry, changes, 'Tabela do IRRF')
        except Exception as e:
            if year == today.year or '404' not in str(e):
                problems.append(f'IRRF {year}: {e}')
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    for name, url in WATCH.items():
        try:
            page = get(url)
            digest = hashlib.sha256(page.split('Compartilhe', 1)[-1][:20000].encode()).hexdigest()
            if state.get(name) not in (None, digest):
                problems.append(f'Página mudou, revisar: {name} ({url})')
            state[name] = digest
        except Exception as e:
            problems.append(f'{name}: {e}')
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False))
    if changes:
        rules['version'] += 1
        rules['conferidoEm'] = today.isoformat()
        rules['changes'] = [{'date': today.isoformat(), 'text': c} for c in changes] + rules['changes']
        RULES.write_text(json.dumps(rules, ensure_ascii=False, indent=1))
    report = ROOT / 'monitor-report.md'
    report.unlink(missing_ok=True)
    if problems:
        report.write_text('\n'.join(f'- {p}' for p in problems) + '\n')
    print('mudanças:', changes or 'nenhuma', '| para revisar:', problems or 'nada')

if __name__ == '__main__':
    sys.exit(main())
