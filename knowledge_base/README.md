# NotoLoop Chatbot Knowledge Base

Place the client's FAQ `.docx` (or `.txt` / `.md`) knowledge base file(s) in this folder:

`NotoLoop-Engine/knowledge_base/`

Once placed here, the seeder (`scripts/seed_initial_data.py`) will automatically parse and sync the Q&As into the `chatbot_faqs` database table on deployment, and the Admin Panel **Chatbot Knowledge Base** menu lets you view, add, edit, or delete entries anytime.
