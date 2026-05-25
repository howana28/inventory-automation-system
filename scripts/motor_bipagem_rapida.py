import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

import pandas as pd

from scripts.utils_contagem import (
    normalizar_codigo_bip,
    normalizar_localizacao_para_arquivo,
    calcular_diferenca,
    classificar_status,
    classificar_criticidade,
    to_int_safe
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
logger = logging.getLogger(__name__)


CAMINHO_BASE_PADRAO = Path("data/processado/estoque_consolidado.csv")
DIRETORIO_SESSOES_RUA_PADRAO = Path("data/processado/contagens_rua")


COLUNAS_OBRIGATORIAS = [
    "cod",
    "descricao",
    "localizacao",
    "ean",
    "marca",
    "estoque_sistema"
]


def extrair_rua(localizacao: str) -> str:
    """
    Extrai a rua a partir da localização.

    Exemplos:
    - "13.11.05 A" -> "13"
    - "07.10.05 B" -> "07"
    """
    localizacao = str(localizacao).strip()

    if not localizacao:
        return "SEM_LOCALIZACAO"

    if "." in localizacao:
        return localizacao.split(".")[0].strip()

    return localizacao


def carregar_base_consolidada(caminho_base: Path = CAMINHO_BASE_PADRAO) -> pd.DataFrame:
    """
    Carrega a base consolidada do sistema.
    """
    if not caminho_base.exists():
        raise FileNotFoundError(
            f"Base consolidada não encontrada em: {caminho_base}. "
            "Gere a base pela API ou CSV antes de iniciar a bipagem."
        )

    df = pd.read_csv(caminho_base, dtype=str, keep_default_na=False)

    faltantes = [col for col in COLUNAS_OBRIGATORIAS if col not in df.columns]
    if faltantes:
        raise ValueError(f"Base consolidada sem colunas obrigatórias: {faltantes}")

    df["cod"] = (
        df["cod"]
        .astype(str)
        .str.strip()
        .str.replace(r"\s+", "", regex=True)
    )

    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()
    df["ean"] = df["ean"].astype(str).str.strip()
    df["marca"] = df["marca"].astype(str).str.strip()
    df["estoque_sistema"] = df["estoque_sistema"].apply(to_int_safe)

    if "imagem_url" not in df.columns:
        df["imagem_url"] = ""

    df["imagem_url"] = df["imagem_url"].astype(str).str.strip()

    df = df[df["cod"] != ""].copy()

    return df.reset_index(drop=True)


def listar_ruas_disponiveis(caminho_base: Path = CAMINHO_BASE_PADRAO) -> List[str]:
    """
    Lista ruas disponíveis a partir da coluna localizacao.
    """
    df = carregar_base_consolidada(caminho_base)

    df["rua"] = df["localizacao"].apply(extrair_rua)

    ruas = (
        df["rua"]
        .fillna("")
        .astype(str)
        .str.strip()
        .replace("", "SEM_LOCALIZACAO")
        .drop_duplicates()
        .sort_values()
        .tolist()
    )

    return ruas


def carregar_base_por_rua(
    rua: str,
    caminho_base: Path = CAMINHO_BASE_PADRAO
) -> pd.DataFrame:
    """
    Carrega todos os produtos cuja localização pertence à rua informada.
    """
    df = carregar_base_consolidada(caminho_base)

    rua = str(rua).strip()

    if not rua:
        raise ValueError("Rua não informada.")

    df["rua"] = df["localizacao"].apply(extrair_rua)

    df_rua = df[df["rua"] == rua].copy()

    if df_rua.empty:
        raise ValueError(f"Nenhum produto encontrado para a rua: {rua}")

    df_rua = df_rua.drop(columns=["rua"], errors="ignore")

    return df_rua.reset_index(drop=True)


class BipagemRapidaRua:
    """
    Motor de bipagem/contagem rápida por rua.

    Regras principais:
    - Conferido = operador clicou em Registrar.
    - Quantidade 0 é permitida e significa: conferido e não encontrado.
    - Registro manual substitui a quantidade do SKU.
    - Bip unitário soma +1.
    """

    def __init__(
        self,
        rua: str,
        diretorio_sessoes: Path = DIRETORIO_SESSOES_RUA_PADRAO
    ):
        self.rua = str(rua).strip()
        self.localizacao = f"RUA_{self.rua}"

        self.diretorio_sessoes = Path(diretorio_sessoes)
        self.diretorio_sessoes.mkdir(parents=True, exist_ok=True)

        self.df_base: pd.DataFrame = pd.DataFrame()

        self.contagens: Dict[str, int] = {}
        self.validades: Dict[str, str] = {}
        self.conferidos: Dict[str, bool] = {}

        self.historico_lancamentos: List[Dict[str, Any]] = []
        self.nao_esperados: List[Dict[str, Any]] = []

        self.mapa_cod: Dict[str, str] = {}
        self.mapa_ean: Dict[str, str] = {}

        self.iniciada_em = datetime.now().isoformat(timespec="seconds")
        self.atualizada_em = self.iniciada_em

        self.carregar_base()

    # -------------------------------------------------------------------------
    # Persistência
    # -------------------------------------------------------------------------
    def caminho_json(self) -> Path:
        nome = normalizar_localizacao_para_arquivo(self.localizacao)
        return self.diretorio_sessoes / f"contagem_{nome}.json"

    def salvar_json(self) -> Path:
        self.atualizada_em = datetime.now().isoformat(timespec="seconds")

        caminho = self.caminho_json()
        caminho.parent.mkdir(parents=True, exist_ok=True)

        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

        logger.info(f"Sessão de bipagem rápida salva em: {caminho}")

        return caminho

    @classmethod
    def carregar_json(cls, caminho_json: Path) -> "BipagemRapidaRua":
        """
        Carrega sessão salva anteriormente.
        """
        caminho_json = Path(caminho_json)

        if not caminho_json.exists():
            raise FileNotFoundError(f"JSON de bipagem não encontrado: {caminho_json}")

        with open(caminho_json, "r", encoding="utf-8") as f:
            dados = json.load(f)

        rua = str(dados.get("rua", "")).strip()

        if not rua:
            localizacao = str(dados.get("localizacao", "")).replace("RUA_", "")
            rua = localizacao.strip()

        instancia = cls(rua=rua)

        instancia.iniciada_em = dados.get("iniciada_em", instancia.iniciada_em)
        instancia.atualizada_em = dados.get("atualizada_em", instancia.atualizada_em)
        instancia.historico_lancamentos = dados.get("historico_lancamentos", [])
        instancia.nao_esperados = dados.get("nao_esperados", [])

        contagens_restauradas = {}
        validades_restauradas = {}
        conferidos_restaurados = {}

        for item in dados.get("itens", []):
            cod = str(item.get("cod", "")).strip()
            contado = to_int_safe(item.get("contado", 0))
            validade = str(item.get("validade", "")).strip()
            conferido = bool(item.get("conferido", False))

            if cod:
                contagens_restauradas[cod] = contado
                validades_restauradas[cod] = validade
                conferidos_restaurados[cod] = conferido

        for cod in instancia.contagens.keys():
            instancia.contagens[cod] = contagens_restauradas.get(cod, 0)
            instancia.validades[cod] = validades_restauradas.get(cod, "")
            instancia.conferidos[cod] = conferidos_restaurados.get(cod, False)

        logger.info(f"Sessão de bipagem restaurada de: {caminho_json}")

        return instancia

    # -------------------------------------------------------------------------
    # Base
    # -------------------------------------------------------------------------
    def carregar_base(self) -> None:
        self.df_base = carregar_base_por_rua(self.rua)

        self.df_base["cod"] = (
            self.df_base["cod"]
            .astype(str)
            .str.strip()
            .str.replace(r"\s+", "", regex=True)
        )

        self.df_base["ean"] = self.df_base["ean"].astype(str).str.strip()
        self.df_base["descricao"] = self.df_base["descricao"].astype(str).str.strip()
        self.df_base["localizacao"] = self.df_base["localizacao"].astype(str).str.strip()
        self.df_base["marca"] = self.df_base["marca"].astype(str).str.strip()
        self.df_base["estoque_sistema"] = self.df_base["estoque_sistema"].apply(to_int_safe)

        if "imagem_url" not in self.df_base.columns:
            self.df_base["imagem_url"] = ""

        self.df_base["imagem_url"] = self.df_base["imagem_url"].astype(str).str.strip()

        self.contagens = {
            str(row["cod"]).strip(): 0
            for _, row in self.df_base.iterrows()
        }

        self.validades = {
            str(row["cod"]).strip(): ""
            for _, row in self.df_base.iterrows()
        }

        self.conferidos = {
            str(row["cod"]).strip(): False
            for _, row in self.df_base.iterrows()
        }

        self._criar_indices_busca()

        logger.info(
            f"Bipagem rápida iniciada para rua '{self.rua}' "
            f"com {len(self.df_base)} itens esperados."
        )

    def _criar_indices_busca(self) -> None:
        self.mapa_cod = {}
        self.mapa_ean = {}

        for _, row in self.df_base.iterrows():
            cod_original = str(row["cod"]).strip()
            ean_original = str(row.get("ean", "")).strip()

            cod_norm = normalizar_codigo_bip(cod_original)
            ean_norm = normalizar_codigo_bip(ean_original)

            if cod_norm:
                self.mapa_cod[cod_norm] = cod_original

            if ean_norm and ean_norm not in self.mapa_ean:
                self.mapa_ean[ean_norm] = cod_original

    def localizar_produto_por_codigo(self, codigo: str) -> Optional[str]:
        codigo_norm = normalizar_codigo_bip(codigo)

        if not codigo_norm:
            return None

        if codigo_norm in self.mapa_cod:
            return self.mapa_cod[codigo_norm]

        if codigo_norm in self.mapa_ean:
            return self.mapa_ean[codigo_norm]

        return None

    def obter_produto(self, cod: str) -> Optional[Dict[str, Any]]:
        cod = str(cod).strip()

        df_item = self.df_base[self.df_base["cod"] == cod]

        if df_item.empty:
            return None

        row = df_item.iloc[0].to_dict()

        return {
            "cod": str(row.get("cod", "")).strip(),
            "descricao": str(row.get("descricao", "")).strip(),
            "localizacao": str(row.get("localizacao", "")).strip(),
            "ean": str(row.get("ean", "")).strip(),
            "marca": str(row.get("marca", "")).strip(),
            "imagem_url": str(row.get("imagem_url", "")).strip(),
            "estoque_sistema": to_int_safe(row.get("estoque_sistema", 0))
        }

    def listar_localizacoes_da_rua(self) -> List[str]:
        """
        Lista todas as localizações da rua.
        """
        return (
            self.df_base["localizacao"]
            .astype(str)
            .str.strip()
            .drop_duplicates()
            .sort_values()
            .tolist()
        )

    def listar_localizacoes_pendentes(self) -> List[str]:
        """
        Lista localizações que ainda possuem pelo menos um SKU não conferido.
        """
        pendentes = []

        for localizacao, df_local in self.df_base.groupby("localizacao"):
            codigos = df_local["cod"].astype(str).str.strip().tolist()

            todos_conferidos = all(
                self.conferidos.get(cod, False)
                for cod in codigos
            )

            if not todos_conferidos:
                pendentes.append(str(localizacao).strip())

        return sorted(pendentes)

    def listar_localizacoes_concluidas(self) -> List[str]:
        """
        Lista localizações onde todos os SKUs já foram conferidos.
        """
        concluidas = []

        for localizacao, df_local in self.df_base.groupby("localizacao"):
            codigos = df_local["cod"].astype(str).str.strip().tolist()

            todos_conferidos = all(
                self.conferidos.get(cod, False)
                for cod in codigos
            )

            if todos_conferidos:
                concluidas.append(str(localizacao).strip())

        return sorted(concluidas)

    def localizacao_concluida(self, localizacao: str) -> bool:
        """
        Verifica se todos os produtos de uma localização foram conferidos.
        """
        localizacao = str(localizacao).strip()

        df_local = self.df_base[
            self.df_base["localizacao"].astype(str).str.strip() == localizacao
        ]

        if df_local.empty:
            return False

        codigos = df_local["cod"].astype(str).str.strip().tolist()

        return all(
            self.conferidos.get(cod, False)
            for cod in codigos
        )

    def produtos_por_localizacao(self, localizacao: str) -> pd.DataFrame:
        """
        Retorna produtos de uma localização.
        """
        localizacao = str(localizacao).strip()

        df = self.df_base[
            self.df_base["localizacao"].astype(str).str.strip() == localizacao
        ].copy()

        df = df.sort_values(by=["cod"]).reset_index(drop=True)

        return df

    # -------------------------------------------------------------------------
    # Registro
    # -------------------------------------------------------------------------
    def registrar_bip(self, codigo: str) -> Dict[str, Any]:
        """
        Registra um bip unitário.

        Regra:
        - bip unitário soma +1 na quantidade atual
        - marca o produto como conferido
        """
        return self.registrar_quantidade(
            codigo=codigo,
            quantidade=1,
            validade="",
            origem="bip",
            modo="somar"
        )

    def registrar_quantidade(
        self,
        codigo: str,
        quantidade: int,
        validade: str = "",
        origem: str = "manual",
        modo: str = "substituir"
    ) -> Dict[str, Any]:
        """
        Registra uma quantidade para um produto.

        Regras:
        - Conferido = clicou em Registrar.
        - Quantidade 0 é permitida e significa:
          produto conferido e não encontrado.
        - modo='substituir': substitui a quantidade atual pelo valor informado.
        - modo='somar': soma a quantidade informada à quantidade atual.
        """
        codigo_original = str(codigo).strip()
        codigo_norm = normalizar_codigo_bip(codigo_original)
        quantidade = to_int_safe(quantidade)
        validade = str(validade).strip()
        modo = str(modo).strip().lower()

        if not codigo_norm:
            return {
                "sucesso": False,
                "tipo": "codigo_vazio",
                "mensagem": "Código vazio. Nenhum lançamento registrado."
            }

        if quantidade < 0:
            return {
                "sucesso": False,
                "tipo": "quantidade_invalida",
                "mensagem": "Quantidade não pode ser negativa."
            }

        timestamp = datetime.now().isoformat(timespec="seconds")

        cod_produto = self.localizar_produto_por_codigo(codigo_norm)

        if cod_produto is None:
            evento = {
                "timestamp": timestamp,
                "codigo": codigo_original,
                "codigo_normalizado": codigo_norm,
                "quantidade": quantidade,
                "validade": validade,
                "rua": self.rua,
                "localizacao": self.localizacao,
                "origem": origem,
                "modo": modo,
                "motivo": "PRODUTO_NAO_ESPERADO_NA_RUA"
            }

            self.nao_esperados.append(evento)

            self.historico_lancamentos.append({
                "timestamp": timestamp,
                "tipo": "nao_esperado",
                "codigo": codigo_original,
                "codigo_normalizado": codigo_norm,
                "quantidade": quantidade,
                "validade": validade,
                "cod": None,
                "origem": origem,
                "modo": modo
            })

            self.salvar_json()

            return {
                "sucesso": False,
                "tipo": "nao_esperado",
                "mensagem": "Produto não esperado nesta rua.",
                "codigo": codigo_original,
                "codigo_normalizado": codigo_norm,
                "quantidade": quantidade,
                "validade": validade
            }

        produto = self.obter_produto(cod_produto)

        if produto is None:
            return {
                "sucesso": False,
                "tipo": "produto_nao_encontrado",
                "mensagem": f"Produto {cod_produto} não encontrado na base da rua."
            }

        quantidade_anterior = to_int_safe(self.contagens.get(cod_produto, 0))
        validade_anterior = str(self.validades.get(cod_produto, "")).strip()
        conferido_anterior = bool(self.conferidos.get(cod_produto, False))

        if modo == "somar":
            nova_quantidade = quantidade_anterior + quantidade
        else:
            nova_quantidade = quantidade

        self.contagens[cod_produto] = nova_quantidade
        self.conferidos[cod_produto] = True

        if validade:
            self.validades[cod_produto] = validade
        elif cod_produto not in self.validades:
            self.validades[cod_produto] = ""

        sistema = produto["estoque_sistema"]
        contado = self.contagens[cod_produto]

        diferenca = calcular_diferenca(contado, sistema)
        status = classificar_status(contado, sistema)
        criticidade = classificar_criticidade(contado, sistema)

        self.historico_lancamentos.append({
            "timestamp": timestamp,
            "tipo": "lancamento",
            "codigo": codigo_original,
            "codigo_normalizado": codigo_norm,
            "quantidade": quantidade,
            "quantidade_anterior": quantidade_anterior,
            "quantidade_nova": nova_quantidade,
            "validade": validade,
            "validade_anterior": validade_anterior,
            "conferido_anterior": conferido_anterior,
            "cod": cod_produto,
            "origem": origem,
            "modo": modo
        })

        self.salvar_json()

        return {
            "sucesso": True,
            "tipo": "produto_contado",
            "mensagem": "Lançamento registrado com sucesso.",
            "produto": {
                "cod": cod_produto,
                "descricao": produto["descricao"],
                "localizacao": produto["localizacao"],
                "ean": produto["ean"],
                "marca": produto["marca"],
                "imagem_url": produto["imagem_url"],
                "sistema": sistema,
                "contado": contado,
                "quantidade_lancada": quantidade,
                "validade": self.validades.get(cod_produto, ""),
                "conferido": self.conferidos.get(cod_produto, False),
                "diferenca": diferenca,
                "status": status,
                "criticidade": criticidade
            }
        }

    def desfazer_ultimo_lancamento(self) -> Dict[str, Any]:
        """
        Desfaz o último lançamento.

        Regras:
        - Se foi lançamento válido, restaura quantidade, validade e conferido anterior.
        - Se foi produto não esperado, remove o último registro de não esperado.
        """
        if not self.historico_lancamentos:
            return {
                "sucesso": False,
                "mensagem": "Não há lançamento para desfazer."
            }

        ultimo = self.historico_lancamentos.pop()

        tipo = ultimo.get("tipo")
        cod = ultimo.get("cod")

        if tipo == "lancamento" and cod:
            quantidade_anterior = to_int_safe(ultimo.get("quantidade_anterior", 0))
            validade_anterior = str(ultimo.get("validade_anterior", "")).strip()
            conferido_anterior = bool(ultimo.get("conferido_anterior", False))

            self.contagens[cod] = quantidade_anterior
            self.validades[cod] = validade_anterior
            self.conferidos[cod] = conferido_anterior

            self.salvar_json()

            produto = self.obter_produto(cod)
            contado = self.contagens.get(cod, 0)
            sistema = produto["estoque_sistema"] if produto else 0

            return {
                "sucesso": True,
                "tipo": "lancamento_desfeito",
                "mensagem": "Último lançamento desfeito.",
                "produto": {
                    "cod": cod,
                    "descricao": produto["descricao"] if produto else "",
                    "localizacao": produto["localizacao"] if produto else "",
                    "ean": produto["ean"] if produto else "",
                    "marca": produto["marca"] if produto else "",
                    "imagem_url": produto["imagem_url"] if produto else "",
                    "sistema": sistema,
                    "contado": contado,
                    "validade": self.validades.get(cod, ""),
                    "conferido": self.conferidos.get(cod, False),
                    "diferenca": calcular_diferenca(contado, sistema),
                    "status": classificar_status(contado, sistema),
                    "criticidade": classificar_criticidade(contado, sistema)
                }
            }

        if tipo == "nao_esperado":
            if self.nao_esperados:
                self.nao_esperados.pop()

            self.salvar_json()

            return {
                "sucesso": True,
                "tipo": "nao_esperado_desfeito",
                "mensagem": "Último item não esperado removido."
            }

        self.salvar_json()

        return {
            "sucesso": True,
            "mensagem": "Último evento removido."
        }

    # Compatibilidade com nomes do motor anterior
    def desfazer_ultimo_bip(self) -> Dict[str, Any]:
        return self.desfazer_ultimo_lancamento()

    # -------------------------------------------------------------------------
    # Resultado
    # -------------------------------------------------------------------------
    def item_para_dict(self, cod: str) -> Dict[str, Any]:
        """
        Converte um item esperado para dicionário validado.
        """
        produto = self.obter_produto(cod)

        if not produto:
            return {}

        sistema = to_int_safe(produto["estoque_sistema"])
        contado = to_int_safe(self.contagens.get(cod, 0))
        conferido = bool(self.conferidos.get(cod, False))

        diferenca = calcular_diferenca(contado, sistema)
        status = classificar_status(contado, sistema)
        criticidade = classificar_criticidade(contado, sistema)

        return {
            "cod": produto["cod"],
            "descricao": produto["descricao"],
            "localizacao": produto["localizacao"],
            "ean": produto["ean"],
            "marca": produto["marca"],
            "imagem_url": produto["imagem_url"],
            "sistema": sistema,
            "contado": contado,
            "validade": self.validades.get(cod, ""),
            "conferido": conferido,
            "diferenca": diferenca,
            "status": status,
            "criticidade": criticidade
        }

    def itens(self) -> List[Dict[str, Any]]:
        """
        Retorna todos os itens esperados com status atualizado.
        """
        resultado = []

        for cod in self.contagens.keys():
            item = self.item_para_dict(cod)

            if item:
                resultado.append(item)

        return resultado

    def dataframe(self) -> pd.DataFrame:
        """
        Retorna a contagem atual em DataFrame.
        """
        return pd.DataFrame(self.itens())

    def resumo(self) -> Dict[str, Any]:
        """
        Retorna resumo da bipagem rápida da rua.
        """
        df = self.dataframe()

        if df.empty:
            return {
                "rua": self.rua,
                "localizacao": self.localizacao,
                "total_skus": 0,
                "conferidos": 0,
                "pendentes": 0,
                "ok": 0,
                "divergentes": 0,
                "criticos": 0,
                "nao_esperados": len(self.nao_esperados),
                "total_lancamentos": len([
                    h for h in self.historico_lancamentos
                    if h.get("tipo") == "lancamento"
                ])
            }

        total_skus = len(df)
        conferidos = int(df["conferido"].fillna(False).astype(bool).sum())
        pendentes = max(total_skus - conferidos, 0)

        ok = int((df["status"] == "OK").sum())
        divergentes = int((df["status"] == "DIVERGENTE").sum())
        criticos = int((df["criticidade"] == "CRITICO").sum())

        return {
            "rua": self.rua,
            "localizacao": self.localizacao,
            "total_skus": total_skus,
            "conferidos": conferidos,
            "pendentes": pendentes,
            "ok": ok,
            "divergentes": divergentes,
            "criticos": criticos,
            "nao_esperados": len(self.nao_esperados),
            "total_lancamentos": len([
                h for h in self.historico_lancamentos
                if h.get("tipo") == "lancamento"
            ])
        }

    def to_dict(self) -> Dict[str, Any]:
        """
        Serializa a sessão em JSON.
        """
        self.atualizada_em = datetime.now().isoformat(timespec="seconds")

        return {
            "rua": self.rua,
            "localizacao": self.localizacao,
            "iniciada_em": self.iniciada_em,
            "atualizada_em": self.atualizada_em,
            "resumo": self.resumo(),
            "itens": self.itens(),
            "nao_esperados": self.nao_esperados,
            "historico_lancamentos": self.historico_lancamentos
        }

    def finalizar(self) -> Path:
        """
        Finaliza a bipagem rápida salvando o JSON.
        """
        caminho = self.salvar_json()

        logger.info(
            f"Bipagem rápida finalizada para rua '{self.rua}'. "
            f"Arquivo: {caminho}"
        )

        return caminho


def criar_ou_carregar_bipagem_rapida(
    rua: str,
    retomar_se_existir: bool = True
) -> BipagemRapidaRua:
    """
    Cria ou retoma uma sessão de bipagem rápida por rua.
    """
    rua = str(rua).strip()

    instancia_temporaria = BipagemRapidaRua(rua=rua)
    caminho_json = instancia_temporaria.caminho_json()

    if retomar_se_existir and caminho_json.exists():
        logger.info(f"Retomando bipagem rápida existente: {caminho_json}")
        return BipagemRapidaRua.carregar_json(caminho_json)

    logger.info(f"Criando nova bipagem rápida para rua: {rua}")
    return instancia_temporaria


if __name__ == "__main__":
    """
    Teste manual rápido.
    """
    try:
        ruas = listar_ruas_disponiveis()

        if not ruas:
            print("Nenhuma rua disponível.")
        else:
            rua_teste = ruas[0]

            bipagem = criar_ou_carregar_bipagem_rapida(
                rua=rua_teste,
                retomar_se_existir=False
            )

            print(f"✅ Bipagem rápida iniciada para rua: {rua_teste}")
            print("Resumo inicial:")
            print(bipagem.resumo())

            print("\nAmostra:")
            print(bipagem.dataframe().head())

            caminho = bipagem.finalizar()
            print(f"\n✅ JSON salvo em: {caminho}")

    except Exception as erro:
        print(f"❌ Erro no teste de bipagem rápida: {erro}")        