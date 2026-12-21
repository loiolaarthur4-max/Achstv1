import streamlit as st
from google import genai
from google.genai import types

st.set_page_config(
    page_title="Agente de IA",
    page_icon="🤖",
    layout="wide",
)

st.title("🤖 Agente de IA com Busca no Google")
st.caption("Use a chave salva nos Secrets ou cole sua API Key na barra lateral.")

# Tenta pegar a chave dos Secrets do Streamlit Cloud (sem quebrar se não existir)
secret_key = ""
try:
    secret_key = str(st.secrets.get("GEMINI_API_KEY", "")).strip()
except Exception:
    secret_key = ""

# --- Barra lateral ---
with st.sidebar:
    st.header("Configurações")

    if secret_key:
        st.success("Chave carregada via Secrets.")
        api_key = secret_key
    else:
        api_key = st.text_input(
            "Chave da API (Gemini Key)",
            type="password",
            placeholder="AIza...",
            help="Fica apenas na memória desta sessão do navegador.",
        ).strip()

    model_name = st.selectbox(
        "Modelo",
        options=["gemini-2.5-flash", "gemini-2.5-pro"],
        index=0,
    )

    usar_busca = st.toggle(
        "Pesquisar no Google em tempo real",
        value=True,
        help="Quando ligado, o Gemini decide quando pesquisar informações atuais no Google.",
    )

    system_instruction = st.text_area(
        "Instrução do agente",
        value=(
            "Você é um agente de IA útil, direto e didático. "
            "Responda em português, explique em passos claros e peça contexto quando faltar. "
            "Quando usar a busca do Google, traga informações atualizadas e cite a fonte."
        ),
        height=130,
    )

    temperature = st.slider("Criatividade (temperature)", 0.0, 1.5, 0.7, 0.1)

    if st.button("Limpar conversa", use_container_width=True):
        st.session_state.messages = []
        st.session_state.pop("chat_session", None)
        st.rerun()

# --- Histórico ---
if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# --- Entrada ---
prompt = st.chat_input("Mande uma tarefa ou pergunta para o agente...")

if prompt:
    if not api_key:
        st.error("Configure GEMINI_API_KEY nos Secrets ou cole sua chave na barra lateral.")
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
        st.session_state.client = client
        st.session_state.chat_session = client.chats.create(
            model=model_name,
            config=config,
        )
        st.session_state.session_sig = session_sig

    with st.chat_message("assistant"):
        with st.spinner("Pensando..." if not usar_busca else "Pensando e pesquisando..."):
            try:
                response = st.session_state.chat_session.send_message(prompt)
                reply = response.text or "(Sem resposta em texto.)"
            except Exception as e:
                reply = f"Erro ao chamar o modelo: `{e}`"
        st.markdown(reply)

    st.session_state.messages.append({"role": "assistant", "content": reply})
