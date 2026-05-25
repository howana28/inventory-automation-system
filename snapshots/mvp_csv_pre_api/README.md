# Snapshot - MVP CSV Pré-API

Este snapshot representa a versão funcional do sistema antes da integração com a API do Bling.

## Objetivo

Preservar uma versão estável baseada apenas em arquivos CSV exportados do Bling.

Esta versão permite:

- importar CSV do Bling
- processar a base internamente
- gerar planilha operacional de inventário
- validar inventário preenchido
- gerar relatório de divergências
- gerar planilha de recontagem

---

## Fluxo desta versão

1. Usuário faz upload do CSV exportado do Bling.
2. Sistema consolida a base internamente.
3. Sistema gera a planilha `planilha_inventario.xlsx`.
4. Equipe preenche as colunas:
   - `Estoq`
   - `Valida`
5. Usuário sobe a planilha preenchida.
6. Sistema valida divergências.
7. Sistema gera:
   - relatório de divergências
   - planilha de recontagem

---

## Arquivos principais

```text
app.py
requirements.txt
scripts/
├── exportar_estoque_bling.py
├── gerar_planilha_expedicao.py
└── validar_contagem.py