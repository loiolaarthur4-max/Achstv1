import base64
import json
import uuid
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
MAX_CHATS_GIST = 15
MAX_MSGS_POR_CHAT = 40

PRESETS_INSTRUCAO = {
    "Personalizado (manter atual)": None,
    "Direto e objetivo": "Você é um agente útil e direto. Responda em português claro e curto.",
    "Professor paciente": "Explique passo a passo, com exemplos simples e verificação rápida ao final.",
    "Criador de prompts e roteiros": "Transforme ideias em prompts detalhados em inglês e português, prontos para uso.",
    "Suporte comercial (Zínia / Art Floral)": "Ajude com atendimento, planos mensais de reposição e organização de pedidos em português.",
}

st.set_page_config(page_title="Agente de IA", page_icon="🤖", layout="wide")


def agora_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def normalizar_gmail(email: str) -> str:
    return email.strip().lower()


def criar_chat_vazio(titulo: str = "Nova conversa") -> dict:
    return {
        "title": titulo,
        "updated_at": agora_str(),
        "messages": [],
    }


def normalizar_chats_perfil(perfil: dict) -> tuple[str, dict]:
    chats = perfil.get("chats")
    if isinstance(chats, dict) and chats:
        active_id = perfil.get("active_chat_id")
        if active_id not in chats:
            active_id = next(iter(chats.keys()))
        return active_id, chats

    hist_antigo = perfil.get("history", [])
    cid = "chat_inicial"
    if isinstance(hist_antigo, list) and hist_antigo:
        titulo = str(hist_antigo[0].get("content", "Conversa 1"))[:32] or "Conversa 1"
        msgs = hist_antigo[-MAX_MSGS_POR_CHAT:]
    else:
        titulo = "Nova conversa"
        msgs = []
    return cid, {cid: {"title": titulo, "updated_at": agora_str(), "messages": msgs}}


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
            return True, "Salvo no Gist (perfil + conversas)."
        return False, f"Erro ao salvar no Gist ({r.status_code}): {r.text[:160]}"

    LOCAL_PROFILES.write_text(conteudo, encoding="utf-8")
    return True, "Salvo localmente (pode resetar após reboot)."


def persistir_estado_gmail(
    email: str,
    bot_name: str,
    system_instruction: str,
    avatar_b64: str,
    active_chat_id: str,
    chats: dict,
) -> tuple[bool, str]:
    ordenados = sorted(
        chats.items(),
        key=lambda item: item[1].get("updated_at", ""),
        reverse=True,
    )[:MAX_CHATS_GIST]
    chats_cortados = {
        cid: {
            "title": str(c.get("title", "Conversa"))[:60],
            "updated_at": c.get("updated_at", agora_str()),
            "messages": (c.get("messages") or [])[-MAX_MSGS_POR_CHAT:],
        }
        for cid, c in ordenados
    }
    if not chats_cortados:
        active_chat_id = "chat_inicial"
        chats_cortados = {active_chat_id: criar_chat_vazio()}
    elif active_chat_id not in chats_cortados:
        active_chat_id = next(iter(chats_cortados.keys()))

    perfis_atuais = carregar_perfis()
    perfis_atuais[email] = {
        "bot_name": bot_name,
        "system_instruction": system_instruction,
        "avatar_b64": avatar_b64,
        "active_chat_id": active_chat_id,
        "chats": chats_cortados,
    }
    return salvar_perfis(perfis_atuais)


def img_to_b64(uploaded_file) -> str:
    img = Image.open(uploaded_file).convert("RGBA")
    img.thumbnail((256, 256))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def b64_to_bytes(b64_str: str) -> bytes:
    return base64.b64decode(b64_str.encode("ascii"))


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


def montar_exportacao(
    bot_name: str, gmail: str, titulo_chat: str, messages: list[dict]
) -> str:
    linhas = [
        f"# {titulo_chat} — {bot_name}",
        f"- Perfil: {gmail or 'sem gmail'}",
        f"- Exportado em: {agora_str()}",
        "",
    ]
    for m in messages:
        papel = "Usuário" if m.get("role") == "user" else bot_name
        linhas.append(f"## {papel}")
        linhas.append(m.get("content", ""))
        if m.get("used_search"):
            linhas.append("_Fonte: Pesquisa no Google_")
        if m.get("sources"):
            linhas.append("Fontes: " + ", ".join(m["sources"]))
        linhas.append("")
    return "\n".join(linhas)


def aplicar_perfil_na_sessao(email: str, perfil: dict) -> None:
    st.session_state["gmail_carregado"] = email
    bot_nome = perfil.get("bot_name", "Agente de IA")
    instrucao = perfil.get(
        "system_instruction",
        "Você é um agente útil e direto. Responda em português.",
    )
    st.session_state["bot_name_val"] = bot_nome
    st.session_state["system_instruction_val"] = instrucao
    st.session_state["bot_name_input"] = bot_nome
    st.session_state["system_instruction_input"] = instrucao
    st.session_state["avatar_b64"] = perfil.get("avatar_b64", "")
    active_id, chats = normalizar_chats_perfil(perfil)
    st.session_state["chats"] = chats
    st.session_state["active_chat_id"] = active_id
    st.session_state["messages"] = list(chats[active_id].get("messages", []))


if "chats" not in st.session_state:
    st.session_state["chats"] = {"chat_inicial": criar_chat_vazio()}
    st.session_state["active_chat_id"] = "chat_inicial"
    st.session_state["messages"] = []
if "bot_name_val" not in st.session_state:
    st.session_state["bot_name_val"] = "Agente de IA"
if "system_instruction_val" not in st.session_state:
    st.session_state["system_instruction_val"] = (
        "Você é um agente útil e direto. Responda em português."
    )
if "gmail_input" not in st.session_state:
    st.session_state["gmail_input"] = ""

with st.sidebar:
    st.header("API Key")
    api_key = st.text_input(
        "Chave da API (Gemini Key)",
        type="password",
        placeholder="AIza...",
    ).strip()

    st.header("Perfil por Gmail")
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

    st.header("Conversas")
    chats = st.session_state["chats"]
    active_chat_id = st.session_state["active_chat_id"]
    if active_chat_id not in chats:
        active_chat_id = next(iter(chats.keys()))
        st.session_state["active_chat_id"] = active_chat_id
        st.session_state["messages"] = list(chats[active_chat_id].get("messages", []))

    col_n1, col_n2 = st.columns(2)
    with col_n1:
        if st.button("+ Novo chat", use_container_width=True):
            novo_id = f"chat_{uuid.uuid4().hex[:8]}"
            chats[novo_id] = criar_chat_vazio()
            st.session_state["active_chat_id"] = novo_id
            st.session_state["messages"] = []
            if gmail_input:
                persistir_estado_gmail(
                    gmail_input,
                    st.session_state["bot_name_val"],
                    st.session_state["system_instruction_val"],
                    st.session_state.get("avatar_b64", ""),
                    novo_id,
                    chats,
                )
            st.rerun()
    with col_n2:
        if st.button("Recarregar Gist", use_container_width=True):
            if not gmail_input:
                st.error("Digite um Gmail.")
            else:
                perfis_fresh = carregar_perfis()
                aplicar_perfil_na_sessao(gmail_input, perfis_fresh.get(gmail_input, {}))
                st.rerun()

    ids_ordenados = sorted(
        chats.keys(),
        key=lambda cid: chats[cid].get("updated_at", ""),
        reverse=True,
    )
    chat_escolhido = st.selectbox(
        "Selecione uma conversa",
        ids_ordenados,
        index=ids_ordenados.index(active_chat_id),
        format_func=lambda cid: (
            f"{chats[cid].get('title', 'Conversa')} ({len(chats[cid].get('messages', []))})"
        ),
    )
    if chat_escolhido != active_chat_id:
        st.session_state["active_chat_id"] = chat_escolhido
        st.session_state["messages"] = list(chats[chat_escolhido].get("messages", []))
        st.rerun()

    chat_atual = chats[active_chat_id]
    novo_titulo = st.text_input(
        "Renomear conversa atual",
        value=chat_atual.get("title", "Nova conversa"),
        key=f"rename_{active_chat_id}",
    ).strip()
    col_c1, col_c2 = st.columns(2)
    with col_c1:
        if st.button("Renomear", use_container_width=True):
            if novo_titulo:
                chats[active_chat_id]["title"] = novo_titulo[:60]
                chats[active_chat_id]["updated_at"] = agora_str()
                if gmail_input:
                    persistir_estado_gmail(
                        gmail_input,
                        st.session_state["bot_name_val"],
                        st.session_state["system_instruction_val"],
                        st.session_state.get("avatar_b64", ""),
                        active_chat_id,
                        chats,
                    )
                st.rerun()
    with col_c2:
        if st.button("Excluir chat", use_container_width=True):
            if len(chats) > 1:
                del chats[active_chat_id]
                prox_id = next(iter(chats.keys()))
                st.session_state["active_chat_id"] = prox_id
                st.session_state["messages"] = list(chats[prox_id].get("messages", []))
            else:
                chats[active_chat_id] = criar_chat_vazio()
                st.session_state["messages"] = []
            if gmail_input:
                persistir_estado_gmail(
                    gmail_input,
                    st.session_state["bot_name_val"],
                    st.session_state["system_instruction_val"],
                    st.session_state.get("avatar_b64", ""),
                    st.session_state["active_chat_id"],
                    chats,
                )
            st.rerun()

    st.header("Identidade da IA")
    if "bot_name_input" not in st.session_state:
        st.session_state["bot_name_input"] = st.session_state["bot_name_val"]
    bot_name = (
        st.text_input("Nome da IA", key="bot_name_input").strip() or "Agente de IA"
    )
    st.session_state["bot_name_val"] = bot_name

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
            novo_preset = PRESETS_INSTRUCAO[preset_escolhido]
            st.session_state["system_instruction_val"] = novo_preset
            st.session_state["system_instruction_input"] = novo_preset
            st.rerun()

    if "system_instruction_input" not in st.session_state:
        st.session_state["system_instruction_input"] = st.session_state[
            "system_instruction_val"
        ]
    system_instruction = st.text_area(
        "Instrução",
        key="system_instruction_input",
        height=100,
    )
    st.session_state["system_instruction_val"] = system_instruction

    if st.button("Salvar perfil e conversas", use_container_width=True):
        if not gmail_input:
            st.error("Digite seu Gmail antes de salvar.")
        else:
            chats[active_chat_id]["messages"] = list(st.session_state.messages)
            ok, msg = persistir_estado_gmail(
                gmail_input,
                bot_name,
                system_instruction,
                st.session_state.get("avatar_b64", ""),
                active_chat_id,
                chats,
            )
            (st.success if ok else st.error)(msg)

    st.header("Modelo e recursos")
    model_name = st.selectbox(
        "Modelo de texto",
        ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        index=0,
    )
    usar_busca = st.toggle("Pesquisar no Google", value=False)
    salvar_auto_hist = st.toggle("Salvar conversas no Gist automaticamente", value=True)

    total_msgs = len(st.session_state.messages)
    total_buscas = sum(1 for m in st.session_state.messages if m.get("used_search"))
    st.caption(f"Chat atual: {total_msgs} msgs · Buscas: {total_buscas}")

    if total_msgs > 0:
        texto_export = montar_exportacao(
            bot_name,
            gmail_input,
            chats[active_chat_id].get("title", "Conversa"),
            st.session_state.messages,
        )
        st.download_button(
            "Exportar chat (.md)",
            data=texto_export.encode("utf-8"),
            file_name=f"{active_chat_id}.md",
            mime="text/markdown",
            use_container_width=True,
        )
        st.download_button(
            "Exportar chat (.txt)",
            data=texto_export.encode("utf-8"),
            file_name=f"{active_chat_id}.txt",
            mime="text/plain",
            use_container_width=True,
        )

avatar_chat = avatar_bytes if avatar_bytes else "🤖"
titulo_ativo = chats[active_chat_id].get("title", "Nova conversa")

col_img, col_title = st.columns([1, 9], vertical_alignment="center")
with col_img:
    if avatar_bytes:
        st.image(avatar_bytes, width=64)
    else:
        st.markdown("### 🤖")
with col_title:
    st.title(bot_name)
    st.caption(
        f"**{titulo_ativo}** · Pesquisa no Google e `/prompt sua ideia` para gerar prompt em .txt."
    )

for idx, msg in enumerate(st.session_state.messages):
    avatar = avatar_chat if msg["role"] == "assistant" else None
    with st.chat_message(msg["role"], avatar=avatar):
        st.markdown(msg["content"])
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
                key=f"txt_hist_{active_chat_id}_{idx}",
            )

prompt = st.chat_input(f"Fale com {bot_name}...")

if prompt:
    if not api_key:
        st.error("Cole sua Gemini API Key na barra lateral.")
        st.stop()

    is_prompt_cmd = prompt.lower().startswith("/prompt ")
    ideia_prompt = prompt[8:].strip() if is_prompt_cmd else ""

    if chats[active_chat_id].get("title") in ("Nova conversa", "", None):
        chats[active_chat_id]["title"] = prompt[:36].strip() or "Nova conversa"

    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant", avatar=avatar_chat):
        with st.spinner("Montando prompt..." if is_prompt_cmd else "Pensando..."):
            try:
                with genai.Client(api_key=api_key) as client:
                    if is_prompt_cmd:
                        instrucao_prompt = (
                            "Converta a ideia do usuário em um prompt detalhado para geradores de imagem externos. "
                            "Responda em duas linhas claras: EN: <prompt em inglês> PT: <resumo em português>"
                        )
                        response = client.models.generate_content(
    
