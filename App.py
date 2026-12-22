import base64
import json
import random
import urllib.parse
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
                return json.loads(alvo["content"])
            return {}
        except Exception as e:
            st.session_state["gist_aviso"] = f"Erro ao ler Gist: {e}"
            return {}

    st.session_state["gist_aviso"] = ""
    if LOCAL_PROFILES.exists():
        return json.loads(LOCAL_PROFILES.read_text(encoding="utf-8"))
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
            return True, "Salvo no Gist (persiste após reboot)."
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


def extrair_imagem_bytes(response) -> bytes | None:
    candidates = getattr(response, "candidates", None) or []
    for cand in candidates:
        content = getattr(cand, "content", None)
        for part in getattr(content, "parts", None) or []:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                data = inline.data
                if isinstance(data, bytes):
                    return data
                if isinstance(data, str):
                    return base64.b64decode(data)
    return None


def parece_imagem(data: bytes, content_type: str) -> bool:
    ctype = (content_type or "").lower()
    if "image/" in ctype:
        return True
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if data.startswith(b"\xff\xd8"):
        return True
    if data.startswith(b"RIFF") and b"WEBP" in data[:16]:
        return True
    return False


def gerar_imagem_fallback(prompt_texto: str) -> tuple[bytes | None, str]:
    texto = prompt_texto.strip()
    if not texto:
        return None, "Prompt vazio."

    encoded = urllib.parse.quote(texto)
    seed = random.randint(1, 999999)
    urls = [
        f"https://image.pollinations.ai/prompt/{encoded}?nologo=true&seed={seed}",
        f"https://pollinations.ai/p/{encoded}?seed={seed}",
    ]
    headers = {"User-Agent": "Mozilla/5.0"}

    ultimo_motivo = "sem resposta"
    for url in urls:
        try:
            r = requests.get(url, headers=headers, timeout=45)
            ctype = (r.headers.get("Content-Type") or "").lower()
            if r.ok and r.content and parece_imagem(r.content, ctype):
                return r.content, "ok"
            ultimo_motivo = f"HTTP {r.status_code} ({ctype or 'sem Content-Type'})"
        except requests.Timeout:
            ultimo_motivo = "timeout (demorou mais de 45s)"
        except Exception as e:
            ultimo_motivo = f"falha de conexão ({type(e).__name__})"

    return None, ultimo_motivo


# --- Barra lateral ---
with st.sidebar:
    st.header("API Key")
    api_key = st.text_input(
        "Chave da API (Gemini Key)",
        type="password",
        placeholder="AIza...",
    ).strip()

    st.header("Perfil por Gmail")
    gmail_input = normalizar_gmail(
        st.text_input("Seu Gmail", placeholder="voce@gmail.com")
    )
    gmail_permitido = normalizar_gmail(str(st.secrets.get("GMAIL_PERMITIDO", "")))

    if gmail_permitido and gmail_input and gmail_input != gmail_permitido:
        st.warning("Esse Gmail não está autorizado a carregar este perfil.")
        st.stop()

    perfis = carregar_perfis() if gmail_input else {}
    if st.session_state.get("gist_aviso"):
        st.warning(st.session_state["gist_aviso"])

    perfil_atual = perfis.get(gmail_input, {}) if gmail_input else {}

    if st.session_state.get("gmail_carregado") != gmail_input:
        st.session_state["gmail_carregado"] = gmail_input
        st.session_state["bot_name"] = perfil_atual.get("bot_name", "Agente de IA")
        st.session_state["system_instruction"] = perfil_atual.get(
            "system_instruction",
            "Você é um agente útil e direto. Responda em português.",
        )
        st.session_state["avatar_b64"] = perfil_atual.get("avatar_b64", "")
        st.session_state["messages"] = []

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

    system_instruction = st.text_area(
        "Instrução",
        key="system_instruction",
        height=100,
    )

    if st.button("Salvar alterações neste Gmail", use_container_width=True):
        if not gmail_input:
            st.error("Digite seu Gmail antes de salvar.")
        else:
            perfis_atuais = carregar_perfis()
            perfis_atuais[gmail_input] = {
                "bot_name": bot_name,
                "system_instruction": system_instruction,
                "avatar_b64": st.session_state.get("avatar_b64", ""),
            }
            ok, msg = salvar_perfis(perfis_atuais)
            (st.success if ok else st.error)(msg)

    st.header("Modelo e recursos")
    model_name = st.selectbox(
        "Modelo de texto",
        ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        index=0,
    )
    image_model = st.selectbox(
        "Modelo de imagem",
        ["gemini-2.5-flash-image", "gemini-3-pro-image-preview"],
        index=0,
    )
    usar_busca = st.toggle("Pesquisar no Google", value=False)
    modo_imagem = st.toggle("Gerar imagem na próxima mensagem", value=False)
    forcar_fallback = st.toggle(
        "Usar gerador externo direto (pular cota 0)",
        value=False,
    )

    if st.button("Limpar conversa", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# --- Cabeçalho ---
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
        "Digite `/imagem sua ideia` ou ligue 'Gerar imagem' para criar uma imagem e baixar em PNG."
    )

# --- Histórico ---
for idx, msg in enumerate(st.session_state.messages):
    avatar = avatar_chat if msg["role"] == "assistant" else None
    with st.chat_message(msg["role"], avatar=avatar):
        if msg.get("type") == "image" and msg.get("image_bytes"):
            st.image(msg["image_bytes"], caption=msg.get("content", ""))
            st.download_button(
                "Baixar PNG",
                data=msg["image_bytes"],
                file_name=f"imagem_{idx}.png",
                mime="image/png",
                key=f"dl_{idx}",
            )
        else:
            st.markdown(msg["content"])

# --- Entrada ---
prompt = st.chat_input(f"Fale com {bot_name}...")

if prompt:
    is_img_request = modo_imagem or prompt.lower().startswith("/imagem ")
    clean_img_prompt = (
        prompt[8:].strip() if prompt.lower().startswith("/imagem ") else prompt
    )

    if not api_key and not (is_img_request and forcar_fallback):
        st.error("Cole sua Gemini API Key na barra lateral.")
        st.stop()

    st.session_state.messages.append(
        {"role": "user", "type": "text", "content": prompt}
    )
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant", avatar=avatar_chat):
        with st.spinner("Gerando imagem..." if is_img_request else "Pensando..."):
            try:
                if is_img_request and forcar_fallback:
                    img_bytes, motivo = gerar_imagem_fallback(clean_img_prompt)
                    if not img_bytes:
                        raise RuntimeError(
                            f"O gerador externo não respondeu agora ({motivo})."
                        )
                    legenda = f"{clean_img_prompt} (gerador externo)"
                    st.image(img_bytes, caption=legenda)
                    st.session_state.messages.append(
                        {
                            "role": "assistant",
                            "type": "image",
                            "content": legenda,
                            "image_bytes": img_bytes,
                        }
                    )
                else:
                    with genai.Client(api_key=api_key) as client:
                        if is_img_request:
                            response = client.models.generate_content(
                                model=image_model,
                                contents=clean_img_prompt,
                                config=types.GenerateContentConfig(
                                    response_modalities=["IMAGE"],
                                ),
                            )
                            img_bytes = extrair_imagem_bytes(response)
                            if not img_bytes:
                                raise RuntimeError(
                                    "O modelo não retornou bytes de imagem."
                                )
                            st.image(img_bytes, caption=clean_img_prompt)
                            st.session_state.messages.append(
                                {
                                    "role": "assistant",
                                    "type": "image",
                                    "content": clean_img_prompt,
                                    "image_bytes": img_bytes,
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
                                if m.get("type", "text") == "text"
                            ]
                            response = client.models.generate_content(
                                model=model_name,
                                contents=contents,
                                config=config,
                            )
                            reply = response.text or "(Sem resposta.)"
                            st.markdown(reply)
                            st.session_state.messages.append(
                                {
                                    "role": "assistant",
                                    "type": "text",
                                    "content": reply,
                                }
                            )
            except Exception as e:
                msg_err = str(e)
                if is_img_request and ("limit: 0" in msg_err or "429" in msg_err):
                    img_bytes, motivo = gerar_imagem_fallback(clean_img_prompt)
                    if img_bytes:
                        legenda = f"{clean_img_prompt} (via fallback externo)"
                        st.image(img_bytes, caption=legenda)
                        st.session_state.messages.append(
                            {
                                "role": "assistant",
                                "type": "image",
                                "content": legenda,
                                "image_bytes": img_bytes,
                            }
                        )
                    else:
                        err = (
                            f"Gemini (`{image_model}`) sem cota (`limit: 0`) e o "
                            f"fallback externo falhou: **{motivo}**."
                        )
                        st.markdown(err)
                        st.session_state.messages.append(
                            {"role": "assistant", "type": "text", "content": err}
                        )
                else:
                    err = f"Erro: `{e}`"
                    st.markdown(err)
                    st.session_state.messages.append(
                        {"role": "assistant", "type": "text", "content": err}
                    )
