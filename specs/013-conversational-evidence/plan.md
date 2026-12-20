# Plan

Python3.11+, existing PostgreSQL and local Bolt, modular monolith. No dependency/schema/model change.
Keep full evidence replies in existing inbox.reply and authorize them before rendering a natural
wire message. Only display changes; persisted source references remain available across restart.
Source-request routing passes a trusted prior sent evidence reply from ChatStore to EvidenceProvider;
strict footer reference parser and current reader reverify original body/metadata without inference.
Bounded recent owner questions supply context to explicit short follow-ups. Strengthen trusted
instructions for component distinctions, partial support and conversational answers.

Files: pao/conversational_evidence.py, chat.py, chat_store.py, chat_evidence.py, chat_retrieval.py,
hybrid_reader.py, retrieval.py; synthetic tests and docs. No authority/filter chosen by model.
Constitution: original verification and no uncertain replay preserved; runtime outside source;
no infrastructure or permissions expansion. Deploy only reviewed code; owner acceptance separate.
