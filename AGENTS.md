# AGENTS.md — TamAGI Coding Guidelines

> For agentic coding assistants working in this repository.

## Project Overview

TamAGI is a local-first AI companion with a FastAPI Python backend and vanilla HTML/JS PWA frontend. It features persistent memory (ChromaDB), an extensible skill system, and a personality engine.

**Stack:** Python 3.11+, FastAPI, Pydantic, ChromaDB, WebSockets

---

## Build / Run / Test Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run the application
python -m backend.main

# Run with custom config
python -m backend.main --config config.yaml

# Docker
docker compose up -d

# Install editable (for development)
pip install -e .
```

**No test suite currently exists.** If adding tests:
- Use `pytest` as the test runner
- Test files: `tests/test_*.py` or `tests/*_test.py`
- Run single test: `pytest tests/test_file.py::test_function -v`

---

## Code Style Guidelines

### Python Standards

**Imports:**
- Always start with `from __future__ import annotations` (enables Python 3.11+ union syntax)
- Order: stdlib → third-party → local (backend.*)
- Use absolute imports: `from backend.core.llm import LLMClient`

**Type Hints:**
- Use union syntax: `str | None`, `list[dict]` (not `Optional`, not `List`)
- Always annotate function parameters and return types
- Use `Any` sparingly from `typing`

**Naming:**
- Classes: `PascalCase` (e.g., `SkillRegistry`, `TamAGIAgent`)
- Functions/variables: `snake_case` (e.g., `execute_skill`, `conversation_id`)
- Constants: `SCREAMING_SNAKE_CASE` (module-level)
- Private methods: `_leading_underscore`
- Abstract base classes: distinguish with `ABC` or descriptive naming

**Docstrings:**
- Triple-quoted at module, class, and function level
- First line is a concise summary
- Use `──` section dividers in large files

### Code Patterns

**Configuration:**
- Use Pydantic `BaseModel` for all config classes
- Access via `backend.config.get_config()` (singleton pattern)

**Error Handling:**
- Return `SkillResult` with `success=False` for skill errors (don't raise)
- Use `HTTPException` for API errors
- Use `try/except` with specific exceptions, log with `logger.exception()`

**Logging:**
- Create module-level logger: `logger = logging.getLogger("tamagi.module")`
- Use structured format: `logger.info("message", extra={"key": value})`

**Skills (Plugin System):**
- Extend `backend.skills.base.Skill`
- Define: `name`, `description`, `parameters` as class attributes
- Implement: `async def execute(self, **kwargs: Any) -> SkillResult`
- Access guardrails via `get_config().guardrails`

**API Endpoints:**
- Use `APIRouter` with prefixes (e.g., `/api`)
- Define Pydantic models for request/response validation
- Use dependency injection where possible

**Frontend (HTML/CSS/JS):**
- Single-file vanilla HTML (no build step)
- CSS custom properties for theming (variables in `:root`)
- Use semantic HTML and vanilla JS (no frameworks)
- All frontend files served as static files from `/frontend`

---

## Project Structure

```
backend/
  api/           # FastAPI routers (REST + WebSocket endpoints)
  core/          # Agent, LLM, memory, personality, identity, dreamer
  skills/        # Skill registry + built-in skills (read, write, exec, web_search)
  main.py        # Application entry point
  config.py      # Configuration management (Pydantic models)
frontend/        # PWA HTML/CSS/JS (vanilla, single-page)
```

---

## Dependencies

Key dependencies (see `pyproject.toml` and `requirements.txt`):
- FastAPI + Uvicorn for HTTP/WebSocket server
- Pydantic v2 for data validation and config
- ChromaDB for vector memory
- httpx for LLM API calls
- ddgs for web search

---

## Security & Guardrails

- All file operations use `backend.config.get_config().guardrails` for path validation
- Check `allowed_read_paths` / `allowed_write_paths` before file operations
- Use `Path.resolve()` and `relative_to()` for path traversal prevention
- Exec skill uses `exec_allowlist` for command filtering

---

## Configuration

Copy `config.example.yaml` to `config.yaml` and customize:
- LLM endpoint (Ollama, OpenAI, etc.)
- Memory backend (chromadb/elasticsearch)
- Guardrails (allowed paths, exec allowlist)
- Server settings (host, port)
