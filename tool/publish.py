"""Valida rules/rules.json, assina e grava rules/rules.signed.json.

Só publica versão maior que a publicada. A chave privada Ed25519 (32 bytes em base64) vem da variável
RULES_SIGNING_KEY e nunca vai para o repositório. Com --verificar URL, confere o que está no ar, sem chave.
"""
import base64, datetime, json, os, pathlib, sys, urllib.request
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'rules/rules.json'
SIGNED = ROOT / 'rules/rules.signed.json'
PUBLIC = base64.b64decode((ROOT / 'rules/public_key.txt').read_text().strip())

def validate(r):
    assert r['schema'] == 1 and isinstance(r['version'], int), 'formato'
    for key in ('minimumWage', 'inss', 'irrf', 'unemployment', 'workWeek'):
        assert r[key], f'{key} vazio'
        for item in r[key]:
            datetime.date.fromisoformat(item['from'])
    assert all(1000 < w['value'] < 10000 for w in r['minimumWage']), 'salário mínimo'
    for key in ('inss', 'irrf'):
        for table in r[key]:
            previous = 0
            for top, rate, *_ in table['brackets']:
                assert 0 <= rate <= 0.5, f'alíquota {key}'
                if top is not None:
                    assert top > previous, f'faixas {key}'
                    previous = top
    for table in r['irrf']:
        red = table['reduction']
        assert abs(red['a'] - red['b'] * red['end']) < 1, 'redução do IRRF'
    assert all(30 <= w['hours'] <= 44 for w in r['workWeek']), 'jornada'

def opened(envelope):
    payload = base64.b64decode(envelope['payload'])
    Ed25519PublicKey.from_public_bytes(PUBLIC).verify(base64.b64decode(envelope['signature']), payload)
    rules = json.loads(payload)
    validate(rules)
    return payload, rules

def main():
    if sys.argv[1:2] == ['--verificar']:
        with urllib.request.urlopen(sys.argv[2], timeout=40) as r:
            _, rules = opened(json.load(r))
            print('HTTP', r.status, '| assinatura válida | versão', rules['version'])
        return
    raw = os.environ.get('RULES_SIGNING_KEY', '').strip()
    assert raw, 'Falta o secret RULES_SIGNING_KEY no repositório.'
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw))
    assert key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw) == PUBLIC, 'Chave não confere com a do app.'
    payload = SOURCE.read_bytes()
    new = json.loads(payload)
    validate(new)
    if SIGNED.exists():
        current, old = opened(json.loads(SIGNED.read_text()))
        if current == payload:
            print('sem mudança; versão', old['version'])
            return
        assert new['version'] > old['version'], 'Conteúdo mudou sem aumentar a versão.'
    SIGNED.write_text(json.dumps({'payload': base64.b64encode(payload).decode(),
                                  'signature': base64.b64encode(key.sign(payload)).decode()}))
    print('publicada a versão', new['version'])

if __name__ == '__main__':
    main()
