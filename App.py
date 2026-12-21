import streamlit as st
from google import genai
from google.genai import types

st.set_page_config(page_title="Agente de IA", page_icon="🤖", layout="wide")
st.title("🤖 Agente de IA")
st.caption("Cole sua Gemini API Key na barra lateral.")

with st.sidebar:
    st.header("API Key")
    api_key = st.text_input("Chave da API (Gemini Key)", type="password", placeholder="AIza...").strip()
    model_name = st.selectbox("Modelo", ["gemini-3.5-flash-lite", "gemini-2.5-flash"], index=0)
    usar_busca = st.toggle("Pesquisar no Google", value=False)
    system_instruction = st.text_area(
        "Instrução",
        value="Você é um agente útil e direto. Responda em português.",
        height=100,
    )
    if st.button("Limpar conversa", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

prompt = st.chat_input("Digite sua mensagem...")

if prompt:
    if not api_key:
        st.error("Cole sua Gemini API Key na barra lateral.")
        st.stop()

    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    tools = [types.Tool(google_search=types.GoogleSearch())] if usar_busca else None
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        tools=tools,
    )

    # Envia o histórico recente junto com o client fresco para evitar client fechado
    contents = [
        types.Content(
            role="user" if m["role"] == "user" else "model",
            parts=[types.Part.from_text(text=m["content"])],
        )
        for m in st.session_state.messages
    ]

    with st.chat_message("assistant"):
        with st.spinner("Pensando..."):
            try:
                with genai.Client(api_key=api_key) as client:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                reply = response.text or "(Sem resposta.)"
            except Exception as e:
                reply = f"Erro: `{e}`"
        st.markdown(reply)

    st.session_state.messages.append({"role": "assistant", "content": reply})
