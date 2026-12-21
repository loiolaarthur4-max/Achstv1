import streamlit as st
from google import genai
from google.genai import types

st.set_page_config(
    page_title="Agente de IA",
    page_icon="🤖",
    layout="wide",
)

st.title("🤖 Agente de IA")
st.caption("Cole sua API Key na barra lateral para usar.")

with st.sidebar:
    st.header("API Key")
    api_key = st.text_input(
        "Chave da API (Gemini Key)",
        type="password",
        placeholder="AIza...",
    ).strip()

    model_name = st.selectbox(
        "Modelo",
        options=["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        index=0,
    )

    usar_busca = st.toggle("Pesquisar no Google", value=True)

    system_instruction = st.text_area(
        "Instrução do agente",
        value=(
            "Você é um agente de IA útil, direto e didático. "
            "Responda em português e cite fontes quando usar a busca do Google."
        ),
        height=120,
    )

    temperature = st.slider("Criatividade", 0.0, 1.5, 0.7, 0.1)

    if st.button("Limpar conversa", use_container_width=True):
        st.session_state.messages = []
        st.session_state.pop("chat_session", None)
        st.rerun()

if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

prompt = st.chat_input("Digite sua mensagem...")

if prompt:
    if not api_key:
        st.error("Cole sua API Key na barra lateral antes de enviar.")
        st.stop()

    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    session_sig = (api_key, model_name, system_instruction, temperature, usar_busca)
    if st.session_state.get("session_sig") != session_sig:
        client = genai.Client(api_key=api_key)
        tools = [types.Tool(google_search=types.GoogleSearch())] if usar_busca else None
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            tools=tools,
        )
        st.session_state.chat_session = client.chats.create(
            model=model_name,
            config=config,
        )
        st.session_state.session_sig = session_sig

    with st.chat_message("assistant"):
        with st.spinner("Pensando..."):
            try:
                response = st.session_state.chat_session.send_message(prompt)
                reply = response.text or "(Sem resposta em texto.)"
            except Exception as e:
                reply = f"Erro: `{e}`"
        st.markdown(reply)

    st.session_state.messages.append({"role": "assistant", "content": reply})
