# Regras trabalhistas do Vida CLT

Parâmetros públicos (salário mínimo, INSS, IRRF, seguro-desemprego, jornada) com fonte e vigência, assinados
com Ed25519. O aplicativo só aceita arquivo com assinatura válida e versão maior. Este repositório contém
apenas as regras e a rotina que as confere; não há código do aplicativo, chaves ou dados de usuários.

A rotina roda diariamente no GitHub Actions. Tabelas numéricas do INSS e IRRF confirmadas são publicadas
sozinhas; outras mudanças abrem uma *issue* para revisão humana.
