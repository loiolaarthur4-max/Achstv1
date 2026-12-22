import base64
import json
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path

import requests
import streamlit as st
from google import genai
from google.genai import types
from PIL import Image

LOCAL_PROFILES = Path("assets/perfis_gmail.json")
LOCAL_PROFILES.parent.mkdir(exist_ok=True)
GIST_FILENAME = "perfis_gmail.json"
MAX_HISTORICO_GIST = 40
TIPOS_DOCUMENTO = ["txt", "md", "csv", "json", "py", "pdf"]

PRESETS_INSTRUCAO = {
    "Personalizado (manter atual)": None,
    "Direto e objetivo": "Você é um agente útil e direto. Responda em português claro e curto.",
    "Professor paciente": "Explique passo a passo, com exemplos simples e verificação rápida ao final.",
    "Criador de prompts e roteiros": "Transforme ideias em prompts detalhados em inglês e português, prontos para uso.",
    "Suporte comercial (Zínia / Art Floral)": "Ajude com atendimento, planos mensais de reposição e organização de pedidos em português.",
}

st.set_page_config(page_title="Agente de IA", page_icon="🤖", layout="wide")

if "messages" not in st.session_state:
    st.session_state.messages = []


def normalizar_gmail(email: str) -> str:
    return email.strip().lower()


def carregar_perfis() -> dict:
    gist_id = str(st.secrets.get("GIST_ID", "")).strip()
    token = str(st.secrets.get("GITHUB_TOKEN", "")).strip()
    if gist_id and token:
        try:
            r = requests.get(
                f"https://api.github.com/gists/{gist_id}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                },
                timeout=15,
            )
            if not r.ok:
                st.session_state["gist_aviso"] = (
                    f"Falha ao ler Gist ({r.status_code}): {r.text[:160]}"
                )
                return {}
            st.session_state["gist_aviso"] = ""
            files = r.json().get("files", {})
            alvo = files.get(GIST_FILENAME) or next(iter(files.values()), None)
            if alvo and alvo.get("content"):
                dados = json.loads(alvo["content"])
                return dados if isinstance(dados, dict) else {}
            return {}
        except Exception as e:
            st.session_state["gist_aviso"] = f"Erro ao ler Gist: {e}"
            return {}

    st.session_state["gist_aviso"] = ""
    if LOCAL_PROFILES.exists():
        dados = json.loads(LOCAL_PROFILES.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    return {}


def salvar_perfis(perfis: dict) -> tuple[bool, str]:
    conteudo = json.dumps(perfis, ensure_ascii=False, indent=2)
    gist_id = str(st.secrets.get("GIST_ID", "")).strip()
    token = str(st.secrets.get("GITHUB_TOKEN", "")).strip()
    if gist_id and token:
        r = requests.patch(
            f"https://api.github.com/gists/{gist_id}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            json={"files": {GIST_FILENAME: {"content": conteudo}}},
            timeout=15,
        )
        if r.ok:
            st.session_state["gist_aviso"] = ""
            return True, "Salvo no Gist (perfil + histórico)."
        return False, f"Erro ao salvar no Gist ({r.status_code}): {r.text[:160]}"

    LOCAL_PROFILES.write_text(conteudo, encoding="utf-8")
    return True, "Salvo localmente (pode resetar após reboot)."


def img_to_b64(uploaded_file) -> str:
    img = Image.open(uploaded_file).convert("RGBA")
    img.thumbnail((256, 256))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def b64_to_bytes(b64_str: str) -> bytes:
    return base64.b64decode(b64_str.encode("ascii"))


def extrair_texto_documento(uploaded_file) -> str:
    nome = uploaded_file.name.lower()
    dados = uploaded_file.getvalue()
    if nome.endswith(".pdf"):
        try:
            from pypdf import PdfReader

            reader = PdfReader(BytesIO(dados))
            texto = "\n".join(p.extract_text() or "" for p in reader.pages[:15]).strip()
            return texto[:12000] if texto else "(PDF sem texto extraível.)"
        except Exception:
            return "(Adicione pypdf no requirements.txt para ler PDFs.)"
    return dados.decode("utf-8", errors="replace")[:12000]


def extrair_fontes_busca(response) -> list[str]:
    fontes = []
    candidates = getattr(response, "candidates", None) or []
    for cand in candidates:
        meta = getattr(cand, "grounding_metadata", None)
        chunks = getattr(meta, "grounding_chunks", None) or []
        for ch in chunks:
            web = getattr(ch, "web", None)
            uri = getattr(web, "uri", None) if web else None
            title = getattr(web, "title", None) if web else None
            if uri and uri not in fontes:
                fontes.append(f"{title} ({uri})" if title else uri)
    return fontes


def gerar_com_retry_e_fallback(
    client: genai.Client,
    model_name: str,
    contents,
    config: types.GenerateContentConfig,
):
    alternativo = (
        "gemini-2.5-flash"
        if model_name != "gemini-2.5-flash"
        else "gemini-3.5-flash-lite"
    )
    modelos = [model_name, model_name, alternativo, alternativo]

    ultimo_erro = None
    for idx, modelo_atual in enumerate(modelos):
        try:
            resp = client.models.generate_content(
                model=modelo_atual,
                contents=contents,
                config=config,
            )
            return resp, modelo_atual
        except Exception as e:
            ultimo_erro = e
            msg = str(e)
            if "503" in msg or "UNAVAILABLE" in msg or "429" in msg:
                time.sleep(1.0 + idx * 0.5)
                continue
            raise
    raise ultimo_erro


def montar_exportacao(bot_name: str, gmail: str, messages: list[dict]) -> str:
    linhas = [
        f"# Conversa com {bot_name}",
        f"- Perfil: {gmail or 'sem gmail'}",
        f"- Exportado em: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
    ]
    for m in messages:
        papel = "Usuário" if m.get("role") == "user" else bot_name
        linhas.append(f"## {papel}")
        linhas.append(m.get("content", ""))
        if m.get("doc_name"):
            linhas.append(f"_Documento: {m['doc_name']}_")
        if m.get("used_search"):
            linhas.append("_Fonte: Pesquisa no Google_")
        if m.get("sources"):
            linhas.append("Fontes: " + ", ".join(m["sources"]))
        linhas.append("")
    return "\n".join(linhas)


def aplicar_perfil_na_sessao(email: str, perfil: dict) -> None:
    st.session_state["gmail_carregado"] = email
    st.session_state["bot_name"] = perfil.get("bot_name", "Agente de IA")
    st.session_state["system_instruction"] = perfil.get(
        "system_instruction",
        "Você é um agente útil e direto. Responda em português.",
    )
    st.session_state["avatar_b64"] = perfil.get("avatar_b64", "")
    hist = perfil.get("history", [])
    st.session_state["messages"] = hist if isinstance(hist, list) else []


def persistir_estado_gmail(
    email: str,
    bot_name: str,
    system_instruction: str,
    avatar_b64: str,
    messages: list[dict],
) -> tuple[bool, str]:
    perfis_atuais = carregar_perfis()
    perfis_atuais[email] = {
        "bot_name": bot_name,
        "system_instruction": system_instruction,
        "avatar_b64": avatar_b64,
        "history": messages[-MAX_HISTORICO_GIST:],
    }
    return salvar_perfis(perfis_atuais)


with st.sidebar:
    st.header("API Key")
    api_key = st.text_input(
        "Chave da API (Gemini Key)",
        type="password",
        placeholder="AIza...",
    ).strip()

    st.header("Perfil por Gmail")
    if "gmail_input" not in st.session_state:
        st.session_state["gmail_input"] = ""

    gmail_input = normalizar_gmail(
        st.text_input("Seu Gmail", key="gmail_input", placeholder="voce@gmail.com")
    )
    gmail_permitido = normalizar_gmail(str(st.secrets.get("GMAIL_PERMITIDO", "")))

    if gmail_permitido and gmail_input and gmail_input != gmail_permitido:
        st.warning("Esse Gmail não está autorizado a carregar este perfil.")
        st.stop()

    perfis = carregar_perfis() if gmail_input else {}
    if st.session_state.get("gist_aviso"):
        st.warning(st.session_state["gist_aviso"])

    if not gmail_input:
        perfis_disponiveis = carregar_perfis()
        if perfis_disponiveis:
            escolhido = st.selectbox(
                "Perfis salvos (troca rápida)",
                [""] + sorted(perfis_disponiveis.keys()),
                index=0,
            )
            if escolhido:
                st.session_state["gmail_input"] = escolhido
                st.rerun()
    elif perfis:
        outros = [k for k in sorted(perfis.keys()) if k != gmail_input]
        if outros:
            troca = st.selectbox("Trocar para outro perfil salvo", [""] + outros)
            if troca:
                st.session_state["gmail_input"] = troca
                st.rerun()

    perfil_atual = perfis.get(gmail_input, {}) if gmail_input else {}

    if st.session_state.get("gmail_carregado") != gmail_input:
        aplicar_perfil_na_sessao(gmail_input, perfil_atual)

    col_r1, col_r2 = st.columns(2)
    with col_r1:
        if st.button("Recarregar Gist", use_container_width=True):
            if not gmail_input:
                st.error("Digite um Gmail.")
            else:
                perfis_fresh = carregar_perfis()
                aplicar_perfil_na_sessao(gmail_input, perfis_fresh.get(gmail_input, {}))
                st.rerun()
    with col_r2:
        if st.button("Limpar conversa", use_container_width=True):
            st.session_state.messages = []
            if gmail_input:
                persistir_estado_gmail(
                    gmail_input,
                    st.session_state.get("bot_name", "Agente de IA"),
                    st.session_state.get("system_instruction", ""),
                    st.session_state.get("avatar_b64", ""),
                    [],
                )
            st.rerun()

    st.header("Identidade da IA")
    bot_name = (
        st.text_input("Nome da IA", key="bot_name").strip() or "Agente de IA"
    )

    uploaded_avatar = st.file_uploader(
        "Importar foto da IA",
        type=["png", "jpg", "jpeg", "webp"],
    )
    if uploaded_avatar is not None:
        st.session_state["avatar_b64"] = img_to_b64(uploaded_avatar)
        st.success("Foto carregada. Clique em Salvar para fixar no Gist.")

    avatar_bytes = (
        b64_to_bytes(st.session_state["avatar_b64"])
        if st.session_state.get("avatar_b64")
        else None
    )
    if avatar_bytes:
        st.image(avatar_bytes, caption=f"Avatar de {bot_name}", width=96)
        if st.button("Remover foto", use_container_width=True):
            st.session_state["avatar_b64"] = ""
            st.rerun()

    preset_escolhido = st.selectbox(
        "Preset de instrução",
        list(PRESETS_INSTRUCAO.keys()),
        index=0,
    )
    if preset_escolhido != "Personalizado (manter atual)":
        if st.button("Aplicar preset", use_container_width=True):
            st.session_state["system_instruction"] = PRESETS_INSTRUCAO[preset_escolhido]
            st.rerun()

    system_instruction = st.text_area(
        "Instrução",
        key="system_instruction",
        height=100,
    )

    if st.button("Salvar perfil e histórico", use_container_width=True):
        if not gmail_input:
            st.error("Digite seu Gmail antes de salvar.")
        else:
            ok, msg = persistir_estado_gmail(
                gmail_input,
                bot_name,
                system_instruction,
                st.session_state.get("avatar_b64", ""),
                st.session_state.messages,
            )
            (st.success if ok else st.error)(msg)

    st.header("Modelo e recursos")
    model_name = st.selectbox(
        "Modelo de texto",
        ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        index=0,
    )
    usar_busca = st.toggle("Pesquisar no Google", value=False)
    salvar_auto_hist = st.toggle("Salvar histórico no Gist automaticamente", value=True)

    total_msgs = len(st.session_state.messages)
    total_buscas = sum(1 for m in st.session_state.messages if m.get("used_search"))
    st.caption(f"Contexto: {total_msgs} mensagens · Buscas: {total_buscas}")

    if total_msgs > 0:
        texto_export = montar_exportacao(bot_name, gmail_input, st.session_state.messages)
        st.download_button(
            "Exportar conversa (.md)",
            data=texto_export.encode("utf-8"),
            file_name="conversa_achstv1.md",
            mime="text/markdown",
            use_container_width=True,
        )
        st.download_button(
            "Exportar conversa (.txt)",
            data=texto_export.encode("utf-8"),
            file_name="conversa_achstv1.txt",
            mime="text/plain",
            use_container_width=True,
        )

avatar_chat = avatar_bytes if avatar_bytes else "🤖"

col_img, col_title = st.columns([1, 9], vertical_alignment="center")
with col_img:
    if avatar_bytes:
        st.image(avatar_bytes, width=64)
    else:
        st.markdown("### 🤖")
with col_title:
    st.title(bot_name)
    st.caption(
        "Envio de documentos (.txt, .md, .csv, .json, .py, .pdf), pesquisa no Google e `/prompt`."
    )

documento_enviado = st.file_uploader(
    "Enviar documento para analisar",
    type=TIPOS_DOCUMENTO,
    key="documento_enviado",
)

for idx, msg in enumerate(st.session_state.messages):
    avatar = avatar_chat if msg["role"] == "assistant" else None
    with st.chat_message(msg["role"], avatar=avatar):
        st.markdown(msg["content"])
        if msg.get("doc_name"):
            st.caption(f"📄 Documento: `{msg['doc_name']}`")
        if msg.get("fallback_model"):
            st.caption(f"⚡ Fallback automático: `{msg['fallback_model']}`")
        if msg.get("used_search"):
            st.caption("🔎 Resposta com Pesquisa no Google")
        if msg.get("sources"):
            with st.expander("Fontes"):
                for src in msg["sources"]:
                    st.write(f"- {src}")
        if msg.get("prompt_txt"):
            st.download_button(
                "Baixar prompt (.txt)",
                data=msg["prompt_txt"].encode("utf-8"),
                file_name=f"prompt_{idx}.txt",
                mime="text/plain",
                key=f"txt_hist_{idx}",
            )

prompt = st.chat_input(f"Fale com {bot_name}...")

if prompt:
    if not api_key:
        st.error("Cole sua Gemini API Key na barra lateral.")
        st.stop()

    is_prompt_cmd = prompt.lower().startswith("/prompt ")
    ideia_prompt = prompt[8:].strip() if is_prompt_cmd else ""

    doc_nome = None
    conteudo_msg = prompt
    if documento_enviado is not None:
        doc_nome = documento_enviado.name
        trecho_doc = extrair_texto_documento(documento_enviado)
        conteudo_msg = (
            f"{prompt}\n\n[Documento: {doc_nome}]\n```\n{trecho_doc}\n```"
        )

    msg_user = {"role": "user", "content": conteudo_msg}
    if doc_nome:
        msg_user["doc_name"] = doc_nome
    st.session_state.messages.append(msg_user)

    with st.chat_message("user"):
        st.markdown(conteudo_msg)
        if doc_nome:
            st.caption(f"📄 Documento: `{doc_nome}`")

    with st.chat_message("assistant", avatar=avatar_chat):
        with st.spinner("Montando prompt..." if is_prompt_cmd else "Pensando..."):
            try:
                with genai.Client(api_key=api_key) as client:
                    if is_prompt_cmd:
                        instrucao_prompt = (
                            "Converta a ideia do usuário em um prompt detalhado para geradores de imagem externos. "
                            "Responda em duas linhas claras: "
                            "EN: <prompt em inglês com estilo, iluminação, composição e sem texto> "
                            "PT: <resumo curto em português>"
                        )
                        entrada_prompt = (
                            f"{ideia_prompt}\n\n{conteudo_msg}"
                            if doc_nome
                            else ideia_prompt
                        )
                        response, modelo_usado = gerar_com_retry_e_fallback(
                            client=client,
                            model_name=model_name,
                            contents=entrada_prompt,
                            config=types.GenerateContentConfig(
                                system_instruction=instrucao_prompt,
                            ),
                        )
                        prompt_gerado = (response.text or ideia_prompt).strip()
                        reply = (
                            "Prompt pronto para colar em outro gerador:\n\n"
                            f"```\n{prompt_gerado}\n```"
                        )
                        st.markdown(reply)
                        if modelo_usado != model_name:
                            st.caption(f"⚡ Fallback automático: `{modelo_usado}`")
                        st.download_button(
                            "Baixar prompt (.txt)",
                            data=prompt_gerado.encode("utf-8"),
                            file_name=f"prompt_{len(st.session_state.messages)}.txt",
                            mime="text/plain",
                            key=f"txt_now_{len(st.session_state.messages)}",
                        )
                        st.session_state.messages.append(
                            {
                                "role": "assistant",
                                "content": reply,
                                "prompt_txt": prompt_gerado,
                                "fallback_model": (
                                    modelo_usado if modelo_usado != model_name else None
                                ),
                            }
                        )
                    else:
                        tools = (
                            [types.Tool(google_search=types.GoogleSearch())]
                            if usar_busca
                            else None
                        )
                        config = types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            tools=tools,
                        )
                        contents = [
                            types.Content(
                                role="user" if m["role"] == "user" else "model",
                                parts=[types.Part.from_text(text=m["content"])],
                            )
                            for m in st.session_state.messages
                        ]
                        response, modelo_usado = gerar_com_retry_e_fallback(
                            client=client,
                            model_name=model_name,
                            contents=contents,
                            config=config,
                        )
                        reply = response.text or "(Sem resposta.)"
                        fontes = extrair_fontes_busca(response) if usar_busca else []

                        st.markdown(reply)
                        if modelo_usado != model_name:
                            st.caption(f"⚡ Fallback automático: `{modelo_usado}`")
                        if usar_busca:
                            st.caption("🔎 Resposta com Pesquisa no Google")
                        if fontes:
                            with st.expander("Fontes"):
                                for src in fontes:
                                    st.write(f"- {src}")

                        st.session_state.messages.append(
                            
