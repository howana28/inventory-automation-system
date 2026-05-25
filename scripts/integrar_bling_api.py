import base64
import json
import logging
import time
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import pandas as pd
import requests


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


CONFIG_PATH = Path("config/bling_credentials.json")
BASE_URL = "https://api.bling.com.br/Api/v3"
TOKEN_URL = f"{BASE_URL}/oauth/token"

PARCIAL_CSV_PATH = Path("data/processado/base_api_parcial.csv")
FALHAS_JSON_PATH = Path("data/processado/falhas_api.json")
CHECKPOINT_JSON_PATH = Path("data/processado/checkpoint_api.json")

EXCLUIDOS_PRELIMINAR_CSV_PATH = Path(
    "data/processado/produtos_excluidos_api_preliminar.csv"
)
EXCLUIDOS_FINAL_CSV_PATH = Path(
    "data/processado/produtos_excluidos_api_final.csv"
)


# -----------------------------------------------------------------------------
# REGRAS INTERNAS DO INVENTÁRIO
# -----------------------------------------------------------------------------
REMOVER_SKU_COM_HIFEN = True

# Remove somente SKUs que COMEÇAM com 8 ou 9.
PREFIXOS_KIT_COMBO = ("8", "9")

REMOVER_FORA_DE_LINHA = True

# Respeita o limite de 3 requisições por segundo da API do Bling.
PAUSA_ENTRE_CHAMADAS = 0.4


# -----------------------------------------------------------------------------
# CREDENCIAIS / OAUTH
# -----------------------------------------------------------------------------
def carregar_credenciais() -> Dict[str, Any]:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Arquivo de credenciais não encontrado: {CONFIG_PATH.resolve()}"
        )

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def salvar_credenciais(config: Dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)

    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def gerar_basic_auth(client_id: str, client_secret: str) -> str:
    credenciais = f"{client_id}:{client_secret}"

    credenciais_base64 = base64.b64encode(
        credenciais.encode("utf-8")
    ).decode("utf-8")

    return f"Basic {credenciais_base64}"


def renovar_access_token() -> str:
    config = carregar_credenciais()

    client_id = config.get("client_id")
    client_secret = config.get("client_secret")
    refresh_token = config.get("refresh_token")

    if not client_id or not client_secret or not refresh_token:
        raise ValueError("Credenciais incompletas para renovação do token.")

    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "1.0",
        "Authorization": gerar_basic_auth(client_id, client_secret)
    }

    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token
    }

    response = requests.post(
        TOKEN_URL,
        headers=headers,
        data=data,
        timeout=60
    )

    if response.status_code >= 400:
        raise ValueError(
            f"Erro ao renovar token | "
            f"status={response.status_code} | resposta={response.text}"
        )

    token_data = response.json()

    config["access_token"] = token_data.get("access_token")
    config["refresh_token"] = token_data.get("refresh_token", refresh_token)
    config["token_type"] = token_data.get("token_type")
    config["expires_in"] = token_data.get("expires_in")
    config["scope"] = token_data.get("scope")

    salvar_credenciais(config)

    logger.info("Access token renovado com sucesso.")

    return config["access_token"]


# -----------------------------------------------------------------------------
# CLIENTE API BLING
# -----------------------------------------------------------------------------
class BlingAPIClient:
    def __init__(self):
        self.config = carregar_credenciais()
        self.access_token = self.config.get("access_token")

        if not self.access_token:
            raise ValueError("Access token não encontrado no arquivo de credenciais.")

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json"
        }

    def _get(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        tentativas: int = 3,
        delay_base: float = 2.0
    ) -> Dict[str, Any]:
        url = f"{BASE_URL}/{endpoint.lstrip('/')}"

        ultimo_erro = None

        for tentativa in range(1, tentativas + 1):
            try:
                response = requests.get(
                    url,
                    headers=self._headers(),
                    params=params,
                    timeout=60
                )

                if response.status_code == 401:
                    logger.warning("Access token expirado. Renovando...")

                    self.access_token = renovar_access_token()

                    response = requests.get(
                        url,
                        headers=self._headers(),
                        params=params,
                        timeout=60
                    )

                if response.status_code == 429:
                    espera = delay_base * (2 ** tentativa)

                    logger.warning(
                        f"Rate limit 429. Aguardando {espera}s antes de retry..."
                    )

                    time.sleep(espera)
                    continue

                if response.status_code >= 400:
                    raise ValueError(
                        f"Erro na API | status={response.status_code} | "
                        f"resposta={response.text[:300]}"
                    )

                return response.json()

            except Exception as erro:
                ultimo_erro = erro

                logger.warning(
                    f"Falha GET {url} | tentativa={tentativa}/{tentativas} | "
                    f"erro={str(erro)[:150]}"
                )

                if tentativa < tentativas:
                    espera = delay_base * tentativa
                    logger.info(f"Aguardando {espera}s antes de retry...")
                    time.sleep(espera)

        raise ValueError(
            f"Falha após {tentativas} tentativas em {url} | erro: {ultimo_erro}"
        )

    def listar_produtos(
        self,
        pagina: int = 1,
        limite: int = 100
    ) -> Dict[str, Any]:
        params = {
            "pagina": pagina,
            "limite": limite
        }

        return self._get("produtos", params=params)

    def listar_todos_produtos(
        self,
        limite: int = 100,
        max_paginas: int = 200
    ) -> List[Dict[str, Any]]:
        todos = []

        for pagina in range(1, max_paginas + 1):
            logger.info(f"Buscando página {pagina}...")

            resposta = self.listar_produtos(
                pagina=pagina,
                limite=limite
            )

            dados = resposta.get("data", [])

            if not dados:
                logger.info("Nenhum produto retornado. Encerrando paginação.")
                break

            todos.extend(dados)

            if len(dados) < limite:
                logger.info("Última página identificada.")
                break

            time.sleep(PAUSA_ENTRE_CHAMADAS)

        logger.info(f"Total de produtos retornados: {len(todos)}")

        return todos

    def obter_produto(self, produto_id: int) -> Dict[str, Any]:
        return self._get(f"produtos/{produto_id}")


# -----------------------------------------------------------------------------
# CHECKPOINT
# -----------------------------------------------------------------------------
def carregar_checkpoint() -> Tuple[int, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Carrega progresso anterior se existir.

    Retorna:
    - índice do último produto processado
    - registros salvos
    - falhas salvas
    """
    if not CHECKPOINT_JSON_PATH.exists():
        return 0, [], []

    try:
        with open(CHECKPOINT_JSON_PATH, "r", encoding="utf-8") as f:
            checkpoint = json.load(f)

        indice = checkpoint.get("indice_ultimo", 0)
        registros = checkpoint.get("registros", [])
        falhas = checkpoint.get("falhas", [])

        logger.info(
            f"Checkpoint encontrado: {indice} produtos já processados. Retomando..."
        )

        return indice, registros, falhas

    except Exception as erro:
        logger.warning(
            f"Não foi possível carregar checkpoint. Recomeçando. Erro: {erro}"
        )

        return 0, [], []


def salvar_checkpoint(
    indice: int,
    registros: List[Dict[str, Any]],
    falhas: List[Dict[str, Any]]
) -> None:
    """
    Salva checkpoint em JSON e também CSV parcial para auditoria.
    """
    CHECKPOINT_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)

    checkpoint = {
        "indice_ultimo": int(indice),
        "registros": registros,
        "falhas": falhas
    }

    with open(CHECKPOINT_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(checkpoint, f, ensure_ascii=False, indent=2)

    if registros:
        df_parcial = pd.DataFrame(registros)

        df_parcial.to_csv(
            PARCIAL_CSV_PATH,
            index=False,
            encoding="utf-8-sig"
        )

    if falhas:
        with open(FALHAS_JSON_PATH, "w", encoding="utf-8") as f:
            json.dump(falhas, f, ensure_ascii=False, indent=2)


# -----------------------------------------------------------------------------
# REGRAS DE FILTRO
# -----------------------------------------------------------------------------
def classificar_motivo_exclusao_inventario(
    cod: str,
    descricao: str = "",
    localizacao: str = ""
) -> str:
    """
    Classifica o motivo de exclusão conforme regras internas do inventário.

    Regras:
    - SKU vazio => remove
    - SKU contendo "-" em qualquer posição => variação
    - SKU começando com MLB => código marketplace
    - SKU com vírgula ou notação científica => inválido
    - SKU não numérico => inválido/modelo/teste
    - SKU começando com 8 ou 9 => kit/combo
    - localização/descrição indicando fora de linha => fora de linha
    """
    cod = str(cod).strip()
    cod = cod.replace("\t", "").replace("\n", "").replace("\r", "").replace(" ", "")

    descricao = str(descricao).strip().upper()
    localizacao = str(localizacao).strip().upper()
    cod_upper = cod.upper()

    if not cod:
        return "CODIGO_VAZIO"

    if REMOVER_SKU_COM_HIFEN and "-" in cod:
        return "VARIACAO_SKU_COM_HIFEN"

    if cod_upper.startswith("MLB"):
        return "CODIGO_MARKETPLACE_MLB"

    if "E+" in cod_upper or "E-" in cod_upper or "," in cod:
        return "CODIGO_FORMATO_INVALIDO"

    if not cod.isdigit():
        return "CODIGO_NAO_NUMERICO"

    if cod.startswith(PREFIXOS_KIT_COMBO):
        return "KIT_COMBO_PREFIXO_8_9"

    if REMOVER_FORA_DE_LINHA:
        if "FL" in localizacao or "FORA DE LINHA" in localizacao:
            return "FORA_DE_LINHA_LOCALIZACAO"

        if "FORA DE LINHA" in descricao:
            return "FORA_DE_LINHA_DESCRICAO"

    return ""


def filtrar_produtos_preliminares(produtos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Filtra produtos elegíveis ainda na listagem da API.

    Filtros técnicos:
    - código preenchido
    - tipo = P
    - situação = A
    - formato = S

    Regras internas:
    - remove SKU com "-"
    - remove SKU começando com 8 ou 9
    - remove SKU não numérico
    """
    elegiveis = []
    excluidos = []

    for item in produtos:
        codigo = str(item.get("codigo", "")).strip()
        codigo = codigo.replace("\t", "").replace("\n", "").replace("\r", "").replace(" ", "")

        nome = str(item.get("nome", "")).strip()
        tipo = str(item.get("tipo", "")).strip()
        situacao = str(item.get("situacao", "")).strip()
        formato = str(item.get("formato", "")).strip()

        motivo = ""

        if not codigo:
            motivo = "CODIGO_VAZIO"
        elif tipo != "P":
            motivo = f"TIPO_NAO_ELEGIVEL_{tipo}"
        elif situacao != "A":
            motivo = f"SITUACAO_NAO_ATIVA_{situacao}"
        elif formato != "S":
            motivo = f"FORMATO_NAO_SIMPLES_{formato}"
        else:
            motivo = classificar_motivo_exclusao_inventario(
                cod=codigo,
                descricao=nome,
                localizacao=""
            )

        if motivo:
            excluidos.append({
                "id": item.get("id"),
                "cod": codigo,
                "descricao": nome,
                "tipo": tipo,
                "situacao": situacao,
                "formato": formato,
                "motivo_exclusao": motivo
            })
            continue

        elegiveis.append(item)

    logger.info(f"Produtos elegíveis após filtro preliminar: {len(elegiveis)}")
    logger.info(f"Produtos excluídos no filtro preliminar: {len(excluidos)}")

    if excluidos:
        EXCLUIDOS_PRELIMINAR_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)

        pd.DataFrame(excluidos).to_csv(
            EXCLUIDOS_PRELIMINAR_CSV_PATH,
            index=False,
            encoding="utf-8-sig"
        )

        logger.info(
            f"Excluídos preliminares salvos em: {EXCLUIDOS_PRELIMINAR_CSV_PATH}"
        )

    return elegiveis


def aplicar_regras_dataframe_final(df: pd.DataFrame) -> pd.DataFrame:
    """
    Aplica regras finais de exclusão no DataFrame já enriquecido.

    Esse filtro é obrigatório porque o checkpoint pode conter produtos antigos
    processados antes das regras novas.

    Remove:
    - SKU com "-"
    - SKU começando com 8 ou 9
    - SKU não numérico
    - SKU marketplace/modelo/teste
    - fora de linha por localização/descrição
    """
    if df.empty:
        return df

    df = df.copy()

    for coluna in ["cod", "descricao", "localizacao"]:
        if coluna not in df.columns:
            df[coluna] = ""

    df["cod"] = (
        df["cod"]
        .astype(str)
        .str.strip()
        .str.replace(r"\s+", "", regex=True)
    )

    df["descricao"] = df["descricao"].astype(str).str.strip()
    df["localizacao"] = df["localizacao"].astype(str).str.strip()

    df["motivo_exclusao"] = df.apply(
        lambda row: classificar_motivo_exclusao_inventario(
            cod=row.get("cod", ""),
            descricao=row.get("descricao", ""),
            localizacao=row.get("localizacao", "")
        ),
        axis=1
    )

    df_excluidos = df[df["motivo_exclusao"] != ""].copy()
    df_validos = df[df["motivo_exclusao"] == ""].copy()

    if not df_excluidos.empty:
        EXCLUIDOS_FINAL_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)

        df_excluidos.to_csv(
            EXCLUIDOS_FINAL_CSV_PATH,
            index=False,
            encoding="utf-8-sig"
        )

        logger.info(f"Produtos removidos no filtro final: {len(df_excluidos)}")
        logger.info(f"Excluídos finais salvos em: {EXCLUIDOS_FINAL_CSV_PATH}")

    df_validos = df_validos.drop(columns=["motivo_exclusao"], errors="ignore")

    return df_validos.reset_index(drop=True)


# -----------------------------------------------------------------------------
# IMAGEM DO PRODUTO
# -----------------------------------------------------------------------------
def extrair_imagem_url_produto(data: Dict[str, Any]) -> str:
    """
    Tenta extrair a URL da imagem do produto do retorno detalhado da API Bling.

    A API do Bling pode retornar imagem em estruturas diferentes. Por isso,
    esta função tenta vários caminhos conhecidos e, ao final, faz uma busca
    recursiva por URLs de imagem dentro do JSON.
    """
    if not isinstance(data, dict):
        return ""

    def eh_url_imagem(valor: Any) -> bool:
        if not isinstance(valor, str):
            return False

        texto = valor.strip()

        if not texto.startswith(("http://", "https://")):
            return False

        texto_lower = texto.lower()

        extensoes = [
            ".jpg",
            ".jpeg",
            ".png",
            ".webp",
            ".gif",
            ".bmp"
        ]

        if any(ext in texto_lower for ext in extensoes):
            return True

        # Alguns CDNs retornam imagem sem extensão clara.
        palavras_imagem = [
            "image",
            "imagem",
            "photo",
            "foto",
            "cdn",
            "bling"
        ]

        return any(palavra in texto_lower for palavra in palavras_imagem)

    # Caminhos diretos possíveis.
    chaves_diretas = [
        "imagemURL",
        "imagemUrl",
        "urlImagem",
        "imageUrl",
        "imagem",
        "linkImagem",
        "linkMiniatura",
        "miniatura",
        "thumbnail",
        "url"
    ]

    for chave in chaves_diretas:
        valor = data.get(chave)

        if eh_url_imagem(valor):
            return valor.strip()

    # Estrutura comum no Bling v3:
    # midia -> imagens -> externas/internas
    midia = data.get("midia", {}) or {}

    if isinstance(midia, dict):
        imagens = midia.get("imagens", {}) or {}

        if isinstance(imagens, dict):
            for grupo in ["externas", "internas"]:
                lista = imagens.get(grupo, []) or []

                if isinstance(lista, list):
                    for item in lista:
                        if not isinstance(item, dict):
                            continue

                        for chave in chaves_diretas + ["link"]:
                            valor = item.get(chave)

                            if eh_url_imagem(valor):
                                return valor.strip()

        if isinstance(imagens, list):
            for item in imagens:
                if not isinstance(item, dict):
                    continue

                for chave in chaves_diretas + ["link"]:
                    valor = item.get(chave)

                    if eh_url_imagem(valor):
                        return valor.strip()

    # Outra possibilidade: data["imagens"] como lista.
    imagens_diretas = data.get("imagens", []) or []

    if isinstance(imagens_diretas, list):
        for item in imagens_diretas:
            if not isinstance(item, dict):
                continue

            for chave in chaves_diretas + ["link"]:
                valor = item.get(chave)

                if eh_url_imagem(valor):
                    return valor.strip()

    # Busca recursiva final por qualquer URL com cara de imagem.
    def buscar_recursivo(obj: Any) -> str:
        if isinstance(obj, dict):
            for valor in obj.values():
                encontrado = buscar_recursivo(valor)

                if encontrado:
                    return encontrado

        elif isinstance(obj, list):
            for item in obj:
                encontrado = buscar_recursivo(item)

                if encontrado:
                    return encontrado

        elif eh_url_imagem(obj):
            return str(obj).strip()

        return ""

    return buscar_recursivo(data)


# -----------------------------------------------------------------------------
# TRANSFORMAÇÃO DO DETALHE
# -----------------------------------------------------------------------------
def transformar_detalhe_em_registro(detalhe: Dict[str, Any]) -> Dict[str, Any]:
    """
    Transforma o detalhe retornado pela API do Bling em uma linha da base consolidada.
    """
    data = detalhe.get("data", {}) or {}
    estoque = data.get("estoque", {}) or {}

    saldo = pd.to_numeric(
        estoque.get("saldoVirtualTotal", 0),
        errors="coerce"
    )

    if pd.isna(saldo):
        saldo = 0

    return {
        "cod": str(data.get("codigo", "")).strip(),
        "descricao": str(data.get("nome", "")).strip(),
        "localizacao": str(estoque.get("localizacao", "")).strip(),
        "ean": str(data.get("gtin", "")).strip(),
        "marca": str(data.get("marca", "")).strip(),
        "imagem_url": extrair_imagem_url_produto(data),
        "estoque_sistema": int(float(saldo))
    }


# -----------------------------------------------------------------------------
# BUSCA PRINCIPAL DA API
# -----------------------------------------------------------------------------
def buscar_base_produtos_bling_api(
    limite: int = 100,
    max_paginas: int = 200,
    retomar: bool = True
) -> pd.DataFrame:
    """
    Busca base completa da API de forma sequencial e segura.

    Fluxo:
    1. Lista produtos da API
    2. Aplica filtro preliminar
    3. Enriquece produto a produto
    4. Usa checkpoint para retomada
    5. Aplica filtro final no DataFrame
    """
    client = BlingAPIClient()

    produtos_brutos = client.listar_todos_produtos(
        limite=limite,
        max_paginas=max_paginas
    )

    produtos_filtrados = filtrar_produtos_preliminares(produtos_brutos)

    total = len(produtos_filtrados)
    logger.info(f"Total de produtos para enriquecer: {total}")

    estimativa_segundos = total * 1.4
    estimativa_minutos = estimativa_segundos / 60

    logger.info(
        f"Tempo estimado de processamento: ~{estimativa_minutos:.0f} minutos"
    )

    indice_inicio = 0
    registros = []
    falhas = []

    if retomar and CHECKPOINT_JSON_PATH.exists():
        indice_inicio, registros, falhas = carregar_checkpoint()

        if indice_inicio > 0:
            logger.info(f"Retomando do produto {indice_inicio + 1}/{total}")

    # Se checkpoint antigo tiver índice maior que o total filtrado atual,
    # o loop não roda, mas o filtro final ainda será aplicado nos registros salvos.
    for i in range(indice_inicio, total):
        item = produtos_filtrados[i]

        produto_id = item.get("id")
        codigo_item = str(item.get("codigo", "")).strip()

        if not produto_id:
            falhas.append({
                "id": None,
                "codigo": codigo_item,
                "erro": "Sem ID"
            })
            continue

        logger.info(
            f"[{i + 1}/{total}] Enriquecendo ID {produto_id} | código: {codigo_item}"
        )

        try:
            detalhe = client.obter_produto(produto_id)

            registro = transformar_detalhe_em_registro(detalhe)

            motivo_exclusao = classificar_motivo_exclusao_inventario(
                cod=registro.get("cod", ""),
                descricao=registro.get("descricao", ""),
                localizacao=registro.get("localizacao", "")
            )

            if motivo_exclusao:
                logger.info(
                    f"  → Ignorado por regra interna: "
                    f"{registro.get('cod', '')} | motivo={motivo_exclusao}"
                )
                continue

            registros.append(registro)

            imagem_ok = bool(
                str(registro.get("imagem_url", "")).strip().startswith(
                    ("http://", "https://")
                )
            )

            logger.info(
                f"  → OK | código={registro['cod']} | "
                f"estoque={registro['estoque_sistema']} | "
                f"imagem={'SIM' if imagem_ok else 'NAO'}"
            )

        except Exception as erro:
            falhas.append({
                "id": produto_id,
                "codigo": codigo_item,
                "erro": str(erro)[:200]
            })

            logger.error(f"  → FALHA: {str(erro)[:150]}")

        if (i + 1) % 50 == 0 or (i + 1) == total:
            salvar_checkpoint(i + 1, registros, falhas)
            logger.info(f"Checkpoint salvo: {i + 1}/{total} processados")

        if i < total - 1:
            time.sleep(PAUSA_ENTRE_CHAMADAS)

    df = pd.DataFrame(registros)

    colunas_esperadas = [
        "cod",
        "descricao",
        "localizacao",
        "ean",
        "marca",
        "imagem_url",
        "estoque_sistema"
    ]

    if df.empty:
        logger.warning("Nenhum produto válido retornado pela API.")
        return pd.DataFrame(columns=colunas_esperadas)

    for coluna in colunas_esperadas:
        if coluna not in df.columns:
            df[coluna] = ""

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
    df["imagem_url"] = df["imagem_url"].astype(str).str.strip()

    df["estoque_sistema"] = (
        pd.to_numeric(df["estoque_sistema"], errors="coerce")
        .fillna(0)
        .astype(int)
    )

    df = df[df["cod"].notna()]
    df = df[df["cod"] != ""]
    df = df[df["cod"].str.lower() != "nan"]

    df = (
        df.sort_values(
            by=["cod", "estoque_sistema"],
            ascending=[True, False]
        )
        .drop_duplicates(subset=["cod"], keep="first")
        .reset_index(drop=True)
    )

    # Filtro final obrigatório.
    # Remove também registros antigos vindos de checkpoint anterior.
    df = aplicar_regras_dataframe_final(df)

    qtd_com_imagem = (
        df["imagem_url"]
        .fillna("")
        .astype(str)
        .str.startswith(("http://", "https://"))
        .sum()
    )

    logger.info(
        f"Base final após regras internas: {len(df)} produtos | "
        f"{len(falhas)} falhas | com imagem: {qtd_com_imagem}"
    )

    return df


# -----------------------------------------------------------------------------
# EXECUÇÃO MANUAL
# -----------------------------------------------------------------------------
if __name__ == "__main__":
    try:
        inicio = time.time()

        retomar = True

        if CHECKPOINT_JSON_PATH.exists():
            print("\n" + "=" * 50)
            print("CHECKPOINT ANTERIOR ENCONTRADO")
            print(f"Arquivo: {CHECKPOINT_JSON_PATH}")
            print("=" * 50)

            resposta = input(
                "Deseja retomar de onde parou? (S/n): "
            ).strip().upper()

            if resposta == "N":
                retomar = False

                CHECKPOINT_JSON_PATH.unlink(missing_ok=True)
                PARCIAL_CSV_PATH.unlink(missing_ok=True)
                FALHAS_JSON_PATH.unlink(missing_ok=True)

                print("Checkpoint apagado. Recomeçando do zero.\n")

        df_api = buscar_base_produtos_bling_api(
            limite=100,
            max_paginas=200,
            retomar=retomar
        )

        fim = time.time()

        print("\n" + "=" * 50)
        print("✅ BASE DA API GERADA COM SUCESSO")
        print("=" * 50)
        print(f"Total final: {len(df_api)} produtos")
        print(
            f"Tempo total: {round(fim - inicio, 1)} segundos "
            f"({round((fim - inicio) / 60, 1)} minutos)"
        )

        if "imagem_url" in df_api.columns:
            qtd_img = (
                df_api["imagem_url"]
                .fillna("")
                .astype(str)
                .str.startswith(("http://", "https://"))
                .sum()
            )
        else:
            qtd_img = 0

        print(f"Produtos com imagem: {qtd_img}")

        print("\nAmostra:")
        colunas_amostra = [
            "cod",
            "descricao",
            "localizacao",
            "ean",
            "marca",
            "imagem_url",
            "estoque_sistema"
        ]

        colunas_amostra = [
            col for col in colunas_amostra
            if col in df_api.columns
        ]

        print(
            df_api[colunas_amostra]
            .head(10)
            .to_string(index=False)
        )

        suspeitos = df_api[
            df_api["cod"].astype(str).str.contains("-", regex=False, na=False)
            | df_api["cod"].astype(str).str.startswith(("8", "9"), na=False)
            | (~df_api["cod"].astype(str).str.match(r"^\d+$", na=False))
        ]

        print("\nValidação filtro SKU:")
        print(
            "Suspeitos restantes com '-', começando com 8/9 ou não numéricos: "
            f"{len(suspeitos)}"
        )

        if not suspeitos.empty:
            print(
                suspeitos[
                    [
                        "cod",
                        "descricao"
                    ]
                ]
                .head(20)
                .to_string(index=False)
            )

    except Exception as erro:
        print(f"\n❌ Erro: {erro}")                