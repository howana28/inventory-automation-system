import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, List

import pandas as pd

from scripts.quebrar_por_localizacao import carregar_base_localizacao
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


DIRETORIO_SESSOES_PADRAO = Path("data/processado/contagens_local")


class ContagemLocal:
    """
    Motor de contagem por localização.

    Responsável por:
    - carregar base de uma localização
    - registrar bips por código ou EAN
    - incrementar contagem
    - validar diferença em tempo real
    - desfazer último bip
    - registrar produtos não esperados
    - salvar sessão em JSON
    """

    def __init__(
        self,
        localizacao: str,
        diretorio_sessoes: Path = DIRETORIO_SESSOES_PADRAO
    ):
        self.localizacao = str(localizacao).strip()
        self.diretorio_sessoes = diretorio_sessoes
        self.diretorio_sessoes.mkdir(parents=True, exist_ok=True)

        self.df_base: pd.DataFrame = pd.DataFrame()
        self.contagens: Dict[str, int] = {}
        self.historico_bips: List[Dict[str, Any]] = []
        self.nao_esperados: List[Dict[str, Any]] = []

        self.mapa_cod: Dict[str, str] = {}
        self.mapa_ean: Dict[str, str] = {}

        self.iniciada_em = datetime.now().isoformat(timespec="seconds")
        self.atualizada_em = self.iniciada_em

        self.carregar_base()

    # -------------------------------------------------------------------------
    # Caminhos e persistência
    # -------------------------------------------------------------------------
    def caminho_json(self) -> Path:
        """
        Caminho padrão do JSON da sessão desta localização.
        """
        nome_local = normalizar_localizacao_para_arquivo(self.localizacao)
        return self.diretorio_sessoes / f"contagem_{nome_local}.json"

    def carregar_base(self) -> None:
        """
        Carrega a base da localização a partir dos arquivos quebrados por local.

        Usa:
            output/inventario_por_local/{LOCAL}.csv

        Se o arquivo ainda não existir, o módulo quebrar_por_localizacao pode gerá-lo.
        """
        self.df_base = carregar_base_localizacao(self.localizacao)

        if self.df_base.empty:
            raise ValueError(f"Nenhum item encontrado para a localização: {self.localizacao}")

        self.df_base["cod"] = self.df_base["cod"].astype(str).str.strip()
        self.df_base["ean"] = self.df_base["ean"].astype(str).str.strip()
        self.df_base["descricao"] = self.df_base["descricao"].astype(str).str.strip()
        self.df_base["marca"] = self.df_base["marca"].astype(str).str.strip()
        self.df_base["localizacao"] = self.df_base["localizacao"].astype(str).str.strip()
        self.df_base["estoque_sistema"] = self.df_base["estoque_sistema"].apply(to_int_safe)

        # Inicializa contagem com zero para todos os produtos esperados.
        self.contagens = {
            str(row["cod"]).strip(): 0
            for _, row in self.df_base.iterrows()
        }

        self._criar_indices_busca()

        logger.info(
            f"Contagem iniciada para localização '{self.localizacao}' "
            f"com {len(self.df_base)} itens esperados."
        )

    def _criar_indices_busca(self) -> None:
        """
        Cria mapas para localizar produto por COD ou EAN.

        O scanner pode ler:
        - SKU/código interno
        - EAN/código de barras

        Ambos devem encontrar o produto correto.
        """
        self.mapa_cod = {}
        self.mapa_ean = {}

        for _, row in self.df_base.iterrows():
            cod_original = str(row["cod"]).strip()
            ean_original = str(row.get("ean", "")).strip()

            cod_norm = normalizar_codigo_bip(cod_original)
            ean_norm = normalizar_codigo_bip(ean_original)

            if cod_norm:
                self.mapa_cod[cod_norm] = cod_original

            if ean_norm:
                # Se houver EAN duplicado, mantém o primeiro encontrado.
                if ean_norm not in self.mapa_ean:
                    self.mapa_ean[ean_norm] = cod_original

    def salvar_json(self) -> Path:
        """
        Salva a sessão atual em JSON.
        """
        self.atualizada_em = datetime.now().isoformat(timespec="seconds")

        payload = self.to_dict()

        caminho = self.caminho_json()
        caminho.parent.mkdir(parents=True, exist_ok=True)

        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        logger.info(f"Sessão de contagem salva em: {caminho}")

        return caminho

    @classmethod
    def carregar_json(
        cls,
        caminho_json: Path
    ) -> "ContagemLocal":
        """
        Carrega uma sessão previamente salva.

        Observação:
        A base da localização é recarregada do CSV atual.
        Depois as contagens/históricos são restaurados do JSON.
        """
        if not caminho_json.exists():
            raise FileNotFoundError(f"JSON de contagem não encontrado: {caminho_json}")

        with open(caminho_json, "r", encoding="utf-8") as f:
            payload = json.load(f)

        localizacao = payload.get("localizacao", "")

        instancia = cls(localizacao=localizacao)

        instancia.iniciada_em = payload.get("iniciada_em", instancia.iniciada_em)
        instancia.atualizada_em = payload.get("atualizada_em", instancia.atualizada_em)
        instancia.historico_bips = payload.get("historico_bips", [])
        instancia.nao_esperados = payload.get("nao_esperados", [])

        contagens_restauradas = {}

        for item in payload.get("itens", []):
            cod = str(item.get("cod", "")).strip()
            contado = to_int_safe(item.get("contado", 0))

            if cod:
                contagens_restauradas[cod] = contado

        for cod in instancia.contagens.keys():
            instancia.contagens[cod] = contagens_restauradas.get(cod, 0)

        logger.info(f"Sessão restaurada de: {caminho_json}")

        return instancia

    # -------------------------------------------------------------------------
    # Busca de produtos
    # -------------------------------------------------------------------------
    def localizar_produto_por_bip(self, codigo_bip: str) -> Optional[str]:
        """
        Localiza o código interno do produto a partir do bip.

        Retorna:
            cod interno se encontrado
            None se não encontrado
        """
        codigo_norm = normalizar_codigo_bip(codigo_bip)

        if not codigo_norm:
            return None

        if codigo_norm in self.mapa_cod:
            return self.mapa_cod[codigo_norm]

        if codigo_norm in self.mapa_ean:
            return self.mapa_ean[codigo_norm]

        return None

    def obter_produto(self, cod: str) -> Optional[Dict[str, Any]]:
        """
        Retorna dados do produto pelo código interno.
        """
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
            "estoque_sistema": to_int_safe(row.get("estoque_sistema", 0))
        }

    # -------------------------------------------------------------------------
    # Operações de contagem
    # -------------------------------------------------------------------------
    def registrar_bip(self, codigo_bip: str) -> Dict[str, Any]:
        """
        Registra um bip/scanner.

        Se o produto existir na localização:
            incrementa contagem em +1

        Se não existir:
            registra como produto não esperado
        """
        codigo_original = str(codigo_bip).strip()
        codigo_norm = normalizar_codigo_bip(codigo_original)

        if not codigo_norm:
            return {
                "sucesso": False,
                "tipo": "codigo_vazio",
                "mensagem": "Código vazio. Nenhum bip registrado."
            }

        cod_produto = self.localizar_produto_por_bip(codigo_norm)

        timestamp = datetime.now().isoformat(timespec="seconds")

        if cod_produto is None:
            evento = {
                "timestamp": timestamp,
                "codigo_bip": codigo_original,
                "codigo_normalizado": codigo_norm,
                "localizacao": self.localizacao,
                "motivo": "PRODUTO_NAO_ESPERADO_NESTA_LOCALIZACAO"
            }

            self.nao_esperados.append(evento)

            self.historico_bips.append({
                "timestamp": timestamp,
                "tipo": "nao_esperado",
                "codigo_bip": codigo_original,
                "codigo_normalizado": codigo_norm,
                "cod": None
            })

            self.salvar_json()

            return {
                "sucesso": False,
                "tipo": "nao_esperado",
                "mensagem": "Produto não esperado nesta localização.",
                "codigo_bip": codigo_original,
                "codigo_normalizado": codigo_norm
            }

        self.contagens[cod_produto] = self.contagens.get(cod_produto, 0) + 1

        produto = self.obter_produto(cod_produto)
        sistema = produto["estoque_sistema"]
        contado = self.contagens[cod_produto]
        diferenca = calcular_diferenca(contado, sistema)
        status = classificar_status(contado, sistema)
        criticidade = classificar_criticidade(contado, sistema)

        self.historico_bips.append({
            "timestamp": timestamp,
            "tipo": "bip",
            "codigo_bip": codigo_original,
            "codigo_normalizado": codigo_norm,
            "cod": cod_produto
        })

        self.salvar_json()

        return {
            "sucesso": True,
            "tipo": "produto_contado",
            "mensagem": "Bip registrado com sucesso.",
            "produto": {
                "cod": cod_produto,
                "descricao": produto["descricao"],
                "ean": produto["ean"],
                "marca": produto["marca"],
                "localizacao": produto["localizacao"],
                "sistema": sistema,
                "contado": contado,
                "diferenca": diferenca,
                "status": status,
                "criticidade": criticidade
            }
        }

    def desfazer_ultimo_bip(self) -> Dict[str, Any]:
        """
        Desfaz o último bip registrado.

        Regras:
        - Se o último evento foi produto válido, decrementa a contagem.
        - Se o último evento foi produto não esperado, remove o último não esperado.
        """
        if not self.historico_bips:
            return {
                "sucesso": False,
                "mensagem": "Não há bip para desfazer."
            }

        ultimo = self.historico_bips.pop()

        tipo = ultimo.get("tipo")

        if tipo == "bip":
            cod = ultimo.get("cod")

            if cod in self.contagens:
                self.contagens[cod] = max(0, self.contagens[cod] - 1)

            self.salvar_json()

            produto = self.obter_produto(cod)
            contado = self.contagens.get(cod, 0)
            sistema = produto["estoque_sistema"] if produto else 0

            return {
                "sucesso": True,
                "tipo": "bip_desfeito",
                "mensagem": "Último bip desfeito.",
                "produto": {
                    "cod": cod,
                    "descricao": produto["descricao"] if produto else "",
                    "sistema": sistema,
                    "contado": contado,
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
                "mensagem": "Último bip não esperado removido."
            }

        self.salvar_json()

        return {
            "sucesso": True,
            "mensagem": "Último evento removido."
        }

    # -------------------------------------------------------------------------
    # Validação e relatórios internos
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
        diferenca = calcular_diferenca(contado, sistema)
        status = classificar_status(contado, sistema)
        criticidade = classificar_criticidade(contado, sistema)

        return {
            "cod": produto["cod"],
            "descricao": produto["descricao"],
            "localizacao": produto["localizacao"],
            "ean": produto["ean"],
            "marca": produto["marca"],
            "sistema": sistema,
            "contado": contado,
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
        Retorna resumo da contagem da localização.
        """
        df = self.dataframe()

        if df.empty:
            return {
                "localizacao": self.localizacao,
                "total_skus": 0,
                "ok": 0,
                "divergentes": 0,
                "criticos": 0,
                "nao_esperados": len(self.nao_esperados),
                "total_bips": len([h for h in self.historico_bips if h.get("tipo") == "bip"])
            }

        total_skus = len(df)
        ok = int((df["status"] == "OK").sum())
        divergentes = int((df["status"] == "DIVERGENTE").sum())
        criticos = int((df["criticidade"] == "CRITICO").sum())

        return {
            "localizacao": self.localizacao,
            "total_skus": total_skus,
            "ok": ok,
            "divergentes": divergentes,
            "criticos": criticos,
            "nao_esperados": len(self.nao_esperados),
            "total_bips": len([h for h in self.historico_bips if h.get("tipo") == "bip"])
        }

    def to_dict(self) -> Dict[str, Any]:
        """
        Serializa sessão para JSON.

        Mantém a estrutura pedida:
        {
          "localizacao": "...",
          "itens": [...]
        }

        E adiciona metadados úteis:
        - iniciada_em
        - atualizada_em
        - resumo
        - nao_esperados
        - historico_bips
        """
        return {
            "localizacao": self.localizacao,
            "iniciada_em": self.iniciada_em,
            "atualizada_em": self.atualizada_em,
            "resumo": self.resumo(),
            "itens": self.itens(),
            "nao_esperados": self.nao_esperados,
            "historico_bips": self.historico_bips
        }

    def finalizar(self) -> Path:
        """
        Finaliza a contagem salvando o JSON.

        A geração de recontagem inteligente fica em outro módulo
        para manter responsabilidades separadas.
        """
        caminho = self.salvar_json()

        logger.info(
            f"Contagem finalizada para localização '{self.localizacao}'. "
            f"Arquivo: {caminho}"
        )

        return caminho


def criar_ou_carregar_contagem(
    localizacao: str,
    retomar_se_existir: bool = True
) -> ContagemLocal:
    """
    Cria uma nova contagem ou retoma uma contagem existente da localização.

    Usado principalmente pelo Streamlit.

    Parâmetros:
    - localizacao: localização escolhida
    - retomar_se_existir: se True, tenta carregar JSON existente

    Retorna:
    - instância de ContagemLocal
    """
    localizacao = str(localizacao).strip()

    instancia_temporaria = ContagemLocal(localizacao=localizacao)
    caminho_json = instancia_temporaria.caminho_json()

    if retomar_se_existir and caminho_json.exists():
        logger.info(f"Retomando contagem existente: {caminho_json}")
        return ContagemLocal.carregar_json(caminho_json)

    logger.info(f"Criando nova contagem para localização: {localizacao}")
    return instancia_temporaria


if __name__ == "__main__":
    """
    Teste manual rápido do motor de contagem.

    Para testar:
    1. Garanta que exista data/processado/estoque_consolidado.csv
    2. Garanta que os arquivos por localização tenham sido gerados
       ou deixe o carregar_base_localizacao gerar automaticamente.
    3. Ajuste a localização abaixo para uma localização existente.
    """

    try:
        local_teste = "SEM_LOCALIZACAO"

        contagem = criar_ou_carregar_contagem(
            localizacao=local_teste,
            retomar_se_existir=False
        )

        print(f"✅ Contagem iniciada para: {contagem.localizacao}")
        print("Resumo inicial:")
        print(contagem.resumo())

        print("\nItens da localização:")
        print(contagem.dataframe().head())

        # Exemplo opcional de bip:
        # resultado = contagem.registrar_bip("123")
        # print(resultado)

        caminho = contagem.finalizar()
        print(f"\n✅ JSON salvo em: {caminho}")

    except Exception as erro:
        print(f"❌ Erro no teste do motor de contagem: {erro}")