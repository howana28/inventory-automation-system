# Automação de Inventário para E-commerce

Sistema em Python + Streamlit para automatizar o processo de inventário de estoque em operação de e-commerce integrada ao ERP Bling.

O objetivo do projeto é reduzir erros manuais, padronizar a contagem física e automatizar a validação entre o estoque contado e o estoque registrado no sistema.

---

## Status do Projeto

Este projeto está em evolução incremental.

### Versão atual funcional

- MVP baseado em CSV exportado do Bling
- Geração de planilha operacional de inventário
- Validação automática de divergências
- Geração de relatório e recontagem
- Dashboard em Streamlit

### Em investigação/evolução

- Integração com API do Bling
- Estratégia de base mestre local
- Atualização dinâmica de estoque
- Futuro app de contagem por código de barras/bip

---

## Principais Funcionalidades

### 1. Importação da base do Bling

Atualmente o sistema aceita arquivos CSV exportados do Bling.

A base importada é processada internamente e transformada em um padrão único para geração da planilha de inventário.

---

### 2. Geração da planilha operacional de inventário

A planilha gerada segue o template operacional com as colunas:

- `Cód`
- `Descrição`
- `Localização`
- `EAN`
- `Marca`
- `Estoq`
- `Valida`

Os campos `Estoq` e `Valida` ficam vazios para preenchimento durante o inventário.

A planilha também possui uma aba técnica chamada `Base_Sistema`, usada para validação posterior.

---

### 3. Validação do inventário

Após o preenchimento da planilha pela equipe, o sistema valida:

- estoque contado
- estoque registrado no sistema
- diferença
- status
- criticidade

---

### 4. Recontagem

Quando existem divergências, o sistema gera uma nova planilha de recontagem apenas com os itens divergentes.

A planilha de recontagem segue o mesmo template operacional e não exibe colunas analíticas, para evitar interferência na nova contagem.

---

## Estrutura do Projeto

```text
inventario_automation_exact/
├── app.py
├── README.md
├── requirements.txt
├── config/
├── data/
│   ├── bruto/
│   └── processado/
├── docs/
├── output/
│   ├── planilhas/
│   └── relatorios/
├── scripts/
│   ├── exportar_estoque_bling.py
│   ├── gerar_planilha_expedicao.py
│   ├── integrar_bling_api.py
│   ├── configurar_bling_oauth.py
│   └── validar_contagem.py
└── snapshots/
    └── mvp_csv_pre_api/
        └── scripts/