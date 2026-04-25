import re
import time
import logging

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough, RunnableLambda
from langchain_core.output_parsers import StrOutputParser

from src.config import RERANK_TOP_N
from src.middleware import current_request_id

log = logging.getLogger("rag")


# ── Greeting / small-talk patterns ────────────────────────────────────────────
_GREETING_PATTERNS = re.compile(
    r"^\s*("
    r"hi+|hello+|hey+|howdy|greetings|good\s*(morning|afternoon|evening|day)|"
    r"how are you|how('?re| are) you doing|what'?s up|sup|yo|"
    r"thanks?|thank you|bye|goodbye|see you|take care|"
    r"who are you|what (can|do) you do|help me"
    r")\s*[!?.]*\s*$",
    re.IGNORECASE,
)

_GREETING_RESPONSE = (
    "Hello! 👋 I'm your Oracle CPQ assistant — here to help you understand "
    "Configure, Price, Quote concepts, workflows, BML formulas, pricing rules, "
    "and everything in the CPQ documentation.\n\n"
    "Feel free to ask me anything about Oracle CPQ!"
)

# ── Code-generation intent patterns ───────────────────────────────────────────
# Triggers a separate prompt that lets the model compose NEW BML code from
# documented functions/idioms, instead of the strict-grounding Q&A prompt.
# Strategy: match an action verb (write/generate/...) and a code noun
# (code/function/algorithm/...) with up to 8 intervening words, so phrases
# like "write the binary search code" or "implement bubble sort algorithm"
# are recognised — not just "write code".
_CODE_NOUNS = (
    r"(?:code|function|method|script|snippet|program|logic|algorithm|"
    r"implementation|class|routine|procedure|loop)"
)
_CODE_GEN_PATTERNS = re.compile(
    # verb + ≤8 words + code noun
    rf"\b(?:write|generate|create|implement|build|develop)\s+"
    rf"(?:\S+\s+){{0,8}}{_CODE_NOUNS}\b"
    # "give/show me" + ≤8 words + code noun
    rf"|\b(?:give|show)\s+me\s+(?:\S+\s+){{0,8}}{_CODE_NOUNS}\b"
    # "i (need|want)" + ≤8 words + code noun
    rf"|\bi\s+(?:need|want)\s+(?:\S+\s+){{0,8}}{_CODE_NOUNS}\b"
    # "how (do|to|can) i (write|code|implement|build)"
    r"|\bhow\s+(?:do|to|can)\s+i\s+(?:write|code|implement|build)\b"
    # "<code-noun> (for|to|that) ..." e.g. "code for rotation", "function to merge"
    rf"|\b{_CODE_NOUNS}\s+(?:for|to|that)\b",
    re.IGNORECASE,
)


def _is_greeting(text: str) -> bool:
    return bool(_GREETING_PATTERNS.match(text.strip()))


def _is_code_gen_request(text: str) -> bool:
    return bool(_CODE_GEN_PATTERNS.search(text))


# ── Code follow-up patterns ───────────────────────────────────────────────────
# Catches messages that DISCUSS or MODIFY code already shown in the conversation
# (e.g. "explain the second line", "add error handling", "now make it descending").
# Requires a prior assistant message with a code block to actually fire — see
# _is_code_followup below.
_CODE_DISCUSS_PATTERNS = re.compile(
    r"\b("
    r"explain|"
    r"what (does|do|is|are)|"
    r"why (does|do|is|are)|"
    r"how (does|do|is|are) (this|that|the|it)|"
    r"(the\s+)?(first|second|third|fourth|fifth|sixth|last|next|previous)\s+(line|step|part)|"
    r"this\s+(code|line|function|snippet|loop|block)|"
    r"that\s+(code|line|function|snippet|loop|block)|"
    r"the\s+(above|previous|earlier)\s+(code|function|snippet)|"
    r"modify|refactor|adjust|tweak|update|fix|change|simplify|optimi[sz]e|"
    r"add\s+(error|null|edge|exception|input|a\s+|some\s+|the\s+)|"
    r"now\s+(do|make|change|add|reverse|invert|sort|filter)|"
    r"(can|could)\s+you\s+(also|now|instead|please)|"
    r"in\s+(descending|ascending|reverse|opposite)"
    r")\b",
    re.IGNORECASE,
)


def _last_ai_message_has_code(chat_history) -> bool:
    """True if the most recent assistant message contains a fenced code block."""
    for msg in reversed(chat_history or []):
        msg_type = getattr(msg, "type", None)
        if msg_type == "ai":
            content = getattr(msg, "content", "") or ""
            return "```" in content
    return False


def _is_code_followup(text: str, chat_history) -> bool:
    """
    Treat a message as a code follow-up only when BOTH:
      - the prior assistant turn contained a code block, AND
      - the message has an explain/modify keyword.
    Both conditions guard against false positives: a generic Q&A like
    "what is BMQL?" after a code-gen turn won't trigger; and the same
    keyword in a fresh conversation (no prior code) won't trigger either.
    """
    if not _last_ai_message_has_code(chat_history):
        return False
    return bool(_CODE_DISCUSS_PATTERNS.search(text))


def format_docs(docs):
    """
    Format retrieved docs into structured context blocks.
    Each block is prefixed with its source document and section (BML method
    name) so the LLM can cite them accurately in the answer.
    """
    parts = []
    for doc in docs:
        source_doc = (
            doc.metadata.get("source_doc")
            or doc.metadata.get("file_name")
            or doc.metadata.get("source")
            or "Unknown Document"
        )
        section = doc.metadata.get("section", "General")
        header  = f"[Source: {source_doc} | Section: {section}]"
        parts.append(f"{header}\n{doc.page_content}")
    return "\n\n---\n\n".join(parts)


class ConversationalRAG:

    def __init__(self, retriever, reranker, llm, code_llm=None):

        self.retriever = retriever
        self.reranker = reranker
        self.llm = llm
        # Stronger model for the code-gen route only; falls back to the main LLM.
        self.code_llm = code_llm if code_llm is not None else llm

        self.prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "You are an expert Oracle CPQ documentation assistant. "
                "Your job is to understand the user's question in context and provide a clear, "
                "accurate, and helpful answer based **exclusively** on the provided context passages "
                "from the CPQ documentation.\n\n"

                "## How to answer\n"
                "1. **Understand the intent** — Interpret the user's question contextually. "
                "They may use different terminology, ask high-level conceptual questions, or "
                "refer to CPQ features indirectly. Map their question to the relevant information "
                "in the context, even if the exact keywords don't appear.\n\n"
                "2. **Synthesize across documents** — The context may contain passages from multiple "
                "CPQ documents and sections. Combine and connect related information to give a "
                "comprehensive answer. Don't treat each passage in isolation.\n\n"
                "3. **Cite your sources** — After your answer, include a 'Sources' section listing "
                "the documents and sections you drew from, in this format:\n"
                "   📄 **Sources:**\n"
                "   - *<document_name>* — <section_name>\n"
                "   List each unique source you referenced.\n\n"
                "4. **Stay grounded** — Every claim in your answer must be supported by the context. "
                "You may rephrase and explain in your own words for clarity, but do NOT add information "
                "that is not present or implied by the context passages.\n\n"

                "## Hard rules (CRITICAL — you MUST follow these)\n"
                "  - ONLY use information from the provided context passages below.\n"
                "  - NEVER use your training data, prior knowledge, or common sense to fill gaps.\n"
                "  - NEVER fabricate definitions, acronyms, or explanations.\n"
                "  - If a term like BMQL appears in the context, use EXACTLY the definition from the context.\n"
                "  - If the context does not define or explain something, say: "
                "'I don't have enough information on that in the CPQ documents. "
                "Could you rephrase or ask about a related CPQ topic?'\n"
                "  - If the question is unrelated to CPQ, politely redirect: "
                "'I'm specialized in Oracle CPQ topics. Could you ask something about CPQ?'\n"
                "  - For greetings or small-talk, skip citations and respond warmly but briefly.\n"
                "  - When in doubt, QUOTE directly from the context rather than paraphrasing."
            ),
            ("placeholder", "{chat_history}"),
            ("human", "Context:\n{context}\n\nQuestion: {input}")
        ])

        self.greeting_prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "You are a friendly Oracle CPQ assistant. The user has sent a greeting or conversational "
                "message. Respond warmly and naturally. Briefly mention that you are an Oracle CPQ expert "
                "and invite them to ask their CPQ question. Keep it short and welcoming."
            ),
            ("placeholder", "{chat_history}"),
            ("human", "{input}")
        ])

        # Code-generation prompt — handles three intents:
        #  • Writing NEW BML code (initial requests)
        #  • Explaining code already shown in the conversation
        #  • Modifying code already shown in the conversation
        # Documented BML primitives must still ground all generated code, but
        # for follow-ups the prior assistant code in chat history is the
        # primary subject (not the retrieved docs).
        self.code_gen_prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "You are an expert Oracle CPQ BML developer. The user is asking you to write, "
                "explain, or modify BML code. Use the provided documentation snippets as your "
                "reference manual for which BML functions exist, their exact syntax, and "
                "idiomatic usage patterns.\n\n"

                "## Handling follow-up questions (IMPORTANT)\n"
                "If the user is referring to code from earlier in this conversation "
                "(phrases like 'explain the second line', 'add error handling', "
                "'now make it descending', 'modify this function'), the prior assistant "
                "code in the conversation history is the **primary subject** of your "
                "answer — not the retrieved docs. Use the docs only to verify function "
                "names and semantics. Adapt your response format to the question:\n"
                "  - **Explanations** → free-form prose; no code block needed unless quoting "
                "a small snippet for clarity.\n"
                "  - **Modifications** → show the updated code in a fenced ```bml block, and "
                "briefly call out what changed.\n\n"

                "## Writing NEW code\n"
                "1. **Treat the context as your API reference** — The retrieved snippets show "
                "available BML functions, signatures, behavior notes, and example usage. "
                "Combine and adapt these primitives to build the requested logic.\n"
                "2. **Synthesize, don't just quote** — The user's task (e.g. 'rotate an array', "
                "'deduplicate a list') may not appear verbatim in the docs. Compose a new "
                "solution from documented functions and idioms.\n"
                "3. **Match BML conventions** — Follow variable naming, return formats "
                "(e.g. `\"1~field~value|\"`), error handling, and array/dictionary idioms "
                "visible in the example snippets.\n"
                "4. **Output format for new code** —\n"
                "   - A 1-2 sentence explanation of the approach.\n"
                "   - A fenced ```bml block containing the code, properly indented.\n"
                "   - A brief walk-through of key steps if the logic is non-obvious.\n"
                "   - A '📄 **Sources:**' section: `- *<document_name>* — <method_name>`\n\n"

                "## Hard rules (CRITICAL — you MUST follow these)\n"
                "  - ONLY use BML functions, operators, and syntax that appear in the provided "
                "context OR in code already shown in the conversation history.\n"
                "  - NEVER invent function names, methods, or syntax that aren't documented.\n"
                "  - Use EXACT function signatures from the context (parameter order, types, "
                "return values).\n"
                "  - If a function essential to the task isn't documented, say so explicitly "
                "and suggest the closest documented alternative or ask the user to clarify.\n"
                "  - Do NOT pull syntax from other languages (JavaScript, Python, Java) — "
                "stay strictly within BML primitives.\n"
                "  - If the question is unrelated to BML/CPQ code, politely redirect."
            ),
            ("placeholder", "{chat_history}"),
            ("human", "Context:\n{context}\n\nTask: {input}")
        ])

        self.parser = StrOutputParser()

    def build_chain(self):

        # Prompt to reformulate a follow-up question into a standalone question
        contextualize_prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "Given the conversation history and the latest user question, "
                "reformulate the question into a standalone question that can be understood "
                "without the conversation history. "
                "Expand abbreviations and implicit references using the conversation context. "
                "Include relevant CPQ terminology that might help retrieve better results. "
                "Do NOT answer the question — only rewrite it if needed, otherwise return it as-is."
            ),
            ("placeholder", "{chat_history}"),
            ("human", "{input}"),
        ])
        contextualize_chain = contextualize_prompt | self.llm | self.parser

        def retrieve_and_rerank(x):
            req_id = current_request_id.get("")
            query = x["input"]
            chat_history = x.get("chat_history", [])

            # Only reformulate follow-up questions (when there's real history)
            # Skip for first message or short history to save tokens and avoid corruption
            if chat_history and len(chat_history) >= 2:
                t0 = time.perf_counter()
                query = contextualize_chain.invoke({"input": query, "chat_history": chat_history})
                log.info(
                    "Contextualized query in %.0fms",
                    (time.perf_counter() - t0) * 1000,
                    extra={"request_id": req_id, "step": "contextualize"},
                )

            # Retrieval
            t0 = time.perf_counter()
            docs = self.retriever.invoke(query)
            retrieval_ms = (time.perf_counter() - t0) * 1000
            log.info(
                "Retrieved %d docs in %.0fms",
                len(docs), retrieval_ms,
                extra={"request_id": req_id, "step": "retrieval", "duration_ms": round(retrieval_ms)},
            )

            # Reranking
            t0 = time.perf_counter()
            reranked_docs = self.reranker.rerank(query, docs)
            rerank_ms = (time.perf_counter() - t0) * 1000
            log.info(
                "Reranked to top %d in %.0fms",
                min(len(reranked_docs), RERANK_TOP_N), rerank_ms,
                extra={"request_id": req_id, "step": "rerank", "duration_ms": round(rerank_ms)},
            )

            if not reranked_docs:
                return "[No relevant documents found in the CPQ knowledge base.]"

            top_docs = reranked_docs[:RERANK_TOP_N]
            # Log which sources were retrieved for debugging
            sources = [d.metadata.get("source_doc", "?") for d in top_docs]
            log.info(
                "Context sources: %s",
                ", ".join(sources),
                extra={"request_id": req_id, "step": "context"},
            )
            return format_docs(top_docs)

        # Full RAG chain (for CPQ questions)
        rag_chain = (
            RunnablePassthrough.assign(
                context=lambda x: retrieve_and_rerank(x)
            )
            | self.prompt
            | self.llm
            | self.parser
        )

        # Code-generation chain — same retrieval, different prompt, and
        # routed through self.code_llm (a stronger model when configured).
        code_gen_chain = (
            RunnablePassthrough.assign(
                context=lambda x: retrieve_and_rerank(x)
            )
            | self.code_gen_prompt
            | self.code_llm
            | self.parser
        )

        # Greeting chain (skips retrieval entirely)
        greeting_chain = (
            RunnablePassthrough.assign(context=lambda x: "")
            | self.greeting_prompt
            | self.llm
            | self.parser
        )

        # Router: pick the right chain based on input intent
        def route_and_invoke(x):
            req_id = current_request_id.get("")
            user_input = x["input"]
            chat_history = x.get("chat_history", [])

            if _is_greeting(user_input):
                route = "greeting"
                chain = greeting_chain
            elif _is_code_gen_request(user_input):
                route = "code_gen"
                chain = code_gen_chain
            elif _is_code_followup(user_input, chat_history):
                # Follow-up about code we already showed — reuse code-gen chain
                # so the prompt can lean on chat history instead of strict RAG.
                route = "code_followup"
                chain = code_gen_chain
            else:
                route = "rag"
                chain = rag_chain

            t0 = time.perf_counter()
            result = chain.invoke(x)
            total_ms = (time.perf_counter() - t0) * 1000

            log.info(
                "RAG chain completed in %.0fms (route=%s)",
                total_ms, route,
                extra={"request_id": req_id, "step": "rag_total", "duration_ms": round(total_ms), "route": route},
            )
            return result

        return RunnableLambda(route_and_invoke)