import streamlit as st
import requests

st.title("Chatbot GLPI + Mistral")

user_question = st.text_input("Posez votre question :")
if st.button("Envoyer"):
    response = requests.post(
        "http://localhost:5000/ask",
        json={"question": user_question}
    )
    st.write("Réponse :", response.json()["answer"])