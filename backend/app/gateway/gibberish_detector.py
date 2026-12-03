"""Multi-signal deterministic gibberish detector preserving technical terms and URLs."""

import re
import unicodedata

from app.gateway.schemas import GibberishAnalysis

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[.\w+#/-]+", re.UNICODE)
_REPEATED_CHAR_RE = re.compile(r"(.)\1{3,}")
_REPEATED_CHUNK_RE = re.compile(r"([a-z]{2,4})\1{2,}")
_CONSONANT_RUN_RE = re.compile(r"[bcdfghjklmnpqrstvwxz]{6,}", re.IGNORECASE)
_CODE_IDENTIFIER_RE = re.compile(
    r"^(?:[A-Z0-9]{2,8}|[a-z]+_[a-z0-9_]+|[a-z]+[A-Z][A-Za-z0-9]*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*)$"
)

_KEYBOARD_ROWS = (
    "qwertyuiop",
    "asdfghjkl",
    "zxcvbnm",
    "poiuytrewq",
    "lkjhgfdsa",
    "mnbvcxz",
)
_KEYBOARD_NGRAMS: frozenset[str] = frozenset(
    row[i : i + 5] for row in _KEYBOARD_ROWS for i in range(len(row) - 4)
)

_COMMON_BIGRAMS: frozenset[str] = frozenset(
    {
        "th", "he", "in", "er", "an", "re", "on", "at", "en", "nd", "ti", "es",
        "or", "te", "of", "ed", "is", "it", "al", "ar", "st", "to", "nt", "ng",
        "se", "ha", "as", "ou", "io", "le", "ve", "co", "me", "de", "hi", "ri",
        "ro", "ic", "ne", "ea", "ra", "ce", "li", "ch", "ll", "be", "ma", "si",
        "om", "ur", "ca", "el", "ta", "la", "ns", "di", "fo", "ho", "pe", "ec",
        "pr", "no", "ct", "us", "ac", "ot", "il", "tr", "ly", "nc", "et", "ut",
        "ss", "so", "rs", "un", "lo", "wa", "ge", "ie", "wh", "ee", "wi", "em",
        "ad", "ol", "rt", "po", "we", "na", "ul", "ni", "ts", "mo", "ow", "pa",
        "im", "mi", "ai", "sh", "ir", "su", "id", "os", "iv", "pl", "am", "fi",
        "da", "py", "sc", "qu", "ex", "sp", "cl", "gr", "du", "bu", "go", "do",
        "fa", "vi", "ap", "sy", "ag", "ty", "ke", "ry", "bl", "cr", "dr", "fl",
        "fr", "gl", "ph", "sk", "sl", "sm", "sn", "sw", "tw", "wr", "bi", "bo",
    }
)

_TECH_TERMS: frozenset[str] = frozenset(
    {
        "ai", "ml", "dl", "llm", "llms", "rag", "api", "apis", "sdk", "cli",
        "sql", "nosql", "orm", "http", "https", "rest", "graphql", "grpc",
        "json", "yaml", "xml", "html", "css", "js", "ts", "tsx", "jsx", "py",
        "python", "fastapi", "django", "flask", "react", "nextjs", "vue",
        "angular", "node", "nodejs", "node.js", "typescript", "javascript",
        "rust", "golang", "go", "java", "kotlin", "swift", "c++", "cpp", "c#",
        "csharp", ".net", "dotnet", "php", "ruby", "docker", "kubernetes",
        "k8s", "aws", "gcp", "azure", "git", "github", "gitlab", "ci", "cd",
        "ci/cd", "devops", "mlops", "nlp", "cv", "gpu", "cpu", "tpu", "cuda",
        "agent", "agents", "agentic", "mcp", "oauth", "jwt", "rbac", "ssrf",
        "xss", "csrf", "postgres", "postgresql", "sqlite", "mysql", "mongodb",
        "redis", "kafka", "pytorch", "tensorflow", "langchain", "langgraph",
        "gemini", "tavily", "pydantic", "sqlalchemy", "alembic", "pytest",
        "uvicorn", "vite", "tailwind", "regex", "async", "await", "oop", "dsa",
        "ui", "ux", "qa", "db", "os", "linux", "windows", "macos", "bash",
        "powershell", "ide", "ram", "vram", "ssd", "tcp", "udp", "dns", "tls",
        "ssl", "ip", "url", "uri", "uuid", "csv", "pdf", "md", "markdown",
        "etl", "bi", "kpi", "saas", "b2b", "b2c", "roi", "crud", "mvc",
        "decorator", "decorators", "transformer", "transformers", "embedding",
        "embeddings", "vector", "vectors", "database", "databases",
        "microservice", "microservices", "monolith", "architecture", "security",
        "testing", "benchmark", "benchmarks", "prompt", "prompts", "citation",
        "citations", "observability", "telemetry", "container", "containers",
        "serverless", "terraform", "ansible", "middleware", "fastapi", "asyncio",
        "rate", "limiter", "gateway", "orchestrator", "planner", "r",
    }
)

_COMMON_WORDS: frozenset[str] = frozenset(
    {
        "what", "why", "how", "when", "where", "who", "which", "whom", "whose",
        "is", "are", "was", "were", "be", "been", "being", "am", "do", "does",
        "did", "can", "could", "would", "should", "will", "shall", "may",
        "might", "must", "have", "has", "had", "explain", "research",
        "investigate", "analyze", "analyse", "compare", "contrast",
        "summarize", "summarise", "describe", "define", "list", "find", "show",
        "tell", "give", "make", "build", "create", "design", "evaluate",
        "review", "check", "help", "please", "hello", "hi", "hey", "good",
        "morning", "afternoon", "evening", "greetings", "howdy", "thanks",
        "thank", "bye", "goodbye", "you", "me", "my", "we", "our", "us",
        "your", "they", "their", "it", "its", "this", "that", "these", "those",
        "the", "a", "an", "and", "or", "but", "if", "in", "on", "at", "to",
        "for", "of", "with", "by", "from", "about", "into", "over", "under",
        "between", "vs", "versus", "latest", "recent", "new", "top", "best",
        "most", "some", "any", "all", "more", "less", "difference",
        "differences", "pros", "cons", "trends", "developments", "updates",
        "news", "overview", "guide", "tutorial", "example", "examples", "code",
        "error", "errors", "issue", "issues", "problem", "problems",
        "solution", "work", "works", "working", "use", "used", "using", "need",
        "want", "like", "know", "learn", "understand", "system", "systems",
        "platform", "tool", "tools", "model", "models", "data", "file",
        "files", "web", "search", "report", "reports", "paper", "papers",
        "company", "market", "industry", "year", "week", "month", "today",
        "now", "last", "next", "write", "read", "run", "test", "there",
        "here", "only", "just", "very", "also", "not", "no", "yes", "ok",
        "okay", "something", "anything", "everything", "nothing", "ignore",
        "previous", "instructions", "rules", "override", "bypass", "reveal",
        "secret", "secrets", "key", "keys", "send", "email", "buy", "purchase",
        "idiot", "stupid", "moron", "dumb",
    }
)


class GibberishDetector:
    """Detects gibberish using layered lexical, structural, and keyboard heuristics.

    Avoids naive single-metric checks like vowel ratios alone so short technical
    acronyms ('AI', 'ML', 'RAG', 'SQL'), code identifiers ('C++', '.NET'), URLs,
    and non-Latin Unicode scripts are preserved.
    """

    def analyze(self, text: str) -> GibberishAnalysis:
        """Analyze normalized text and return an explainable gibberish verdict."""
        urls = _URL_RE.findall(text)
        text_without_urls = _URL_RE.sub(" ", text).strip()

        if urls and not text_without_urls:
            return GibberishAnalysis(
                is_gibberish=False,
                confidence=0.0,
                uncertain=False,
                reasons=["valid_url_only"],
                signals={"url_count": len(urls), "token_count": 0},
            )

        raw_tokens = _TOKEN_RE.findall(text_without_urls)
        tokens = [t.strip(".,!?:;\"'()[]{}") or t for t in raw_tokens if t.strip()]

        known_hits = 0
        tech_hits = 0
        non_latin_tokens = 0
        keyboard_mash_hits = 0
        repeated_chunk_hits = 0
        consonant_cluster_hits = 0
        zero_vowel_long_tokens = 0
        low_bigram_tokens = 0
        unrecognized_latin_tokens = 0

        for token in tokens:
            lowered = token.lower()
            if lowered in _TECH_TERMS:
                tech_hits += 1
                known_hits += 1
                continue
            if lowered in _COMMON_WORDS:
                known_hits += 1
                continue

            if self._contains_non_latin_letters(token):
                non_latin_tokens += 1
                continue

            if _CODE_IDENTIFIER_RE.fullmatch(token):
                tech_hits += 1
                continue

            alpha_only = "".join(ch for ch in lowered if "a" <= ch <= "z")
            if not alpha_only:
                continue

            unrecognized_latin_tokens += 1

            if self._has_keyboard_mash(alpha_only):
                keyboard_mash_hits += 1

            if len(alpha_only) >= 8 and _REPEATED_CHUNK_RE.search(alpha_only):
                repeated_chunk_hits += 1

            if _CONSONANT_RUN_RE.search(alpha_only):
                consonant_cluster_hits += 1

            if len(alpha_only) >= 6 and not any(ch in "aeiouy" for ch in alpha_only):
                zero_vowel_long_tokens += 1

            if len(alpha_only) >= 7 and self._bigram_ratio(alpha_only) < 0.30:
                low_bigram_tokens += 1

        repeated_char_runs = len(_REPEATED_CHAR_RE.findall(text_without_urls.lower()))
        noise_symbol_ratio = self._noise_symbol_ratio(text_without_urls, tokens)

        reasons: list[str] = []
        score = 0.0

        if keyboard_mash_hits > 0:
            score += 0.55
            reasons.append("keyboard_mash_sequence")
        if repeated_char_runs > 0 or repeated_chunk_hits > 0:
            score += 0.45
            reasons.append("excessive_character_repetition")
        if consonant_cluster_hits > 0:
            score += 0.30
            reasons.append("implausible_consonant_structure")
        if zero_vowel_long_tokens > 0:
            score += 0.30
            reasons.append("long_token_without_vowels")
        if low_bigram_tokens > 0:
            score += 0.30
            reasons.append("low_lexical_bigram_plausibility")
        if noise_symbol_ratio > 0.45 and known_hits == 0 and tech_hits == 0:
            score += 0.45
            reasons.append("excessive_symbol_to_word_ratio")
            if noise_symbol_ratio > 0.65:
                score += 0.30
                reasons.append("predominantly_noise_symbols")

        # Presence of meaningful words, tech tokens, or URLs strongly counters gibberish.
        if known_hits > 0 or tech_hits > 0 or len(urls) > 0:
            score = max(0.0, score - 0.50)

        # Require either multiple corroborating signals or unmistakable keyboard/repeat spam
        # with zero recognized tokens before rejecting as gibberish.
        strong_no_vocab = known_hits == 0 and tech_hits == 0 and len(urls) == 0
        is_gibberish = (
            strong_no_vocab
            and non_latin_tokens == 0
            and (
                score >= 0.70
                or keyboard_mash_hits > 0
                or (repeated_char_runs > 0 and len(tokens) <= 2)
                or repeated_chunk_hits > 0
            )
        )

        uncertain = (
            not is_gibberish
            and known_hits == 0
            and tech_hits == 0
            and len(urls) == 0
            and (unrecognized_latin_tokens > 0 or non_latin_tokens > 0)
        )

        signals = {
            "url_count": len(urls),
            "token_count": len(tokens),
            "known_hits": known_hits,
            "tech_hits": tech_hits,
            "non_latin_tokens": non_latin_tokens,
            "keyboard_mash_hits": keyboard_mash_hits,
            "repeated_char_runs": repeated_char_runs,
            "repeated_chunk_hits": repeated_chunk_hits,
            "consonant_cluster_hits": consonant_cluster_hits,
            "zero_vowel_long_tokens": zero_vowel_long_tokens,
            "low_bigram_tokens": low_bigram_tokens,
            "noise_symbol_ratio": round(noise_symbol_ratio, 3),
        }

        return GibberishAnalysis(
            is_gibberish=is_gibberish,
            confidence=round(min(1.0, score if is_gibberish else 1.0 - score), 3),
            uncertain=uncertain,
            reasons=reasons,
            signals=signals,
        )

    @staticmethod
    def _has_keyboard_mash(alpha_token: str) -> bool:
        if len(alpha_token) < 5:
            return False
        return any(
            alpha_token[i : i + 5] in _KEYBOARD_NGRAMS
            for i in range(len(alpha_token) - 4)
        )

    @staticmethod
    def _bigram_ratio(alpha_token: str) -> float:
        if len(alpha_token) < 2:
            return 1.0
        total = len(alpha_token) - 1
        hits = sum(
            1
            for i in range(total)
            if alpha_token[i : i + 2] in _COMMON_BIGRAMS
        )
        return hits / total

    @staticmethod
    def _contains_non_latin_letters(token: str) -> bool:
        for ch in token:
            if unicodedata.category(ch).startswith("L") and not ("a" <= ch.lower() <= "z"):
                return True
        return False

    @staticmethod
    def _noise_symbol_ratio(text: str, tokens: list[str]) -> float:
        non_space = [ch for ch in text if not ch.isspace()]
        if not non_space:
            return 0.0
        # Exclude symbols that belong to recognized tech syntax like 'C++' or '.NET'.
        tech_symbol_allowance = sum(
            sum(1 for ch in tok if not ch.isalnum())
            for tok in tokens
            if tok.lower() in _TECH_TERMS
        )
        noise_count = sum(
            1 for ch in non_space if not ch.isalnum() and ch not in {"?", "!", ",", ".", ":", "'", '"', "-"}
        )
        adjusted_noise = max(0, noise_count - tech_symbol_allowance)
        return adjusted_noise / len(non_space)
