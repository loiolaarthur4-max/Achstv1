from io import BytesIO
from pathlib import Path
import streamlit as st
from google import genai
from google.genai import types
from PIL import Image

ASSETS_DIR = Path("assets")
ASSETS_DIR.mkdir(exist_ok=True)
AVATAR_PATH = ASSETS_DIR / "avatar_ia.png"

st.set_page_config(page_title="Agente de IA", page_icon="🤖", layout="wide")

# --- Estado inicial ---
if "messages" not in st.session_state:
    st.session_state.messages = []
if "bot_name" not in st.session_state:
    st.session_state.bot_name = "Agente de IA"

# --- Barra lateral ---
with st.sidebar:
    st.header("API Key")
    api_key = st.text_input(
        "Chave da API (Gemini Key)",
        type="password",
        placeholder="AIza...",
    ).strip()

    st.header("Identidade da IA")
    bot_name = st.text_input("Nome da IA", value=st.session_state.bot_name).strip() or "Agente de IA"
    st.session_state.bot_name = bot_name

    uploaded_avatar = st.file_uploader(
        "Importar foto da IA (arquivos)",
        type=["png", "jpg", "jpeg", "webp"],
    )
    if uploaded_avatar is not None:
        img = Image.open(uploaded_avatar).convert("RGBA")
        img.save(AVATAR_PATH, format="PNG")
        st.success("Foto salva como avatar da IA!")

    if AVATAR_PATH.exists():
        st.image(str(AVATAR_PATH), caption=f"Avatar de {bot_name}", width=96)
        if st.button("Remover foto salva", use_container_width=True):
            AVATAR_PATH.unlink(missing_ok=True)
            st.rerun()

    st.header("Modelo e recursos")
    model_name = st.selectbox(
        "Modelo de texto",
        ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        index=0,
    )
    image_model = st.selectbox(
        "Modelo de imagem",
        ["imagen-3.0-generate-002", "imagen-4.0-generate-001"],
        index=0,
    )
    usar_busca = st.toggle("Pesquisar no Google", value=False)
    modo_imagem = st.toggle("Gerar imagem na próxima mensagem", value=False)

    system_instruction = st.text_area(
        "Instrução",
        value=f"Você é {bot_name}, um agente útil e direto. Responda em português.",
        height=100,
    )

    if st.button("Limpar conversa", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# --- Cabeçalho ---
avatar_ia = str(AVATAR_PATH) if AVATAR_PATH.exists() else "🤖"

col_img, col_title = st.columns([1, 9], vertical_alignment="center")
with col_img:
    if AVATAR_PATH.exists():
        st.image(avatar_ia, width=64)
    else:
        st.markdown("### 🤖")
with col_title:
    st.title(bot_name)
    st.caption("Dica: ligue 'Gerar imagem' ou digite `/imagem sua ideia` para criar uma imagem.")

# --- Histórico ---
for msg in st.session_state.messages:
    avatar = avatar_ia if msg["role"] == "assistant" else None
    with st.chat_message(msg["role"], avatar=avatar):
        if msg.get("type") == "image" and msg.get("image_bytes"):
            st.image(msg["image_bytes"], caption=msg.get("content", ""))
        else:
            st.markdown(msg["content"])

# --- Entrada ---
prompt = st.chat_input(f"Fale com {bot_name}...")

if prompt:
    if not api_key:
        st.error("Cole sua Gemini API Key na barra lateral.")
        st.stop()

    st.session_state.messages.append({"role": "user", "type": "text", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    is_img_request = modo_imagem or prompt.lower().startswith("/imagem ")
    clean_img_prompt = prompt[8:].strip() if prompt.lower().startswith("/imagem ") else prompt

    with st.chat_message("assistant", avatar=avatar_ia):
        with st.spinner("Gerando imagem..." if is_img_request else "Pensando..."):
            try:
                with genai.Client(api_key=api_key) as client:
                    if is_img_request:
                        result = client.models.generate_images(
                            model=image_model,
                            prompt=clean_img_prompt,
                            config=types.GenerateImagesConfig(number_of_images=1),
                        )
                        img_bytes = result.generated_images[0].image.image_bytes
                        st.image(img_bytes, caption=clean_img_prompt)
                        st.session_state.messages.append({
                            "role": "assistant",
                            "type": "image",
                            "content": clean_img_prompt,
                            "image_bytes": img_bytes,
                        })
                    else:
                        tools = [types.Tool(google_search=types.GoogleSearch())] if usar_busca else None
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
                        st.session_state.messages.append({
                            "role": "assistant",
                            "type": "text",
                            "content": reply,
                        })
            except Exception as e:
                err = f"Erro: `{e}`"
                st.markdown(err)
                st.session_state.messages.append({
                    "role": "assistant",
                    "type": "text",
                    "content": err,
                })
