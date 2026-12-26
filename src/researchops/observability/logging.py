# src/researchops/observability/logging.py  (Week 4)
import logging

import structlog


def setup_logging(level: str = "INFO") -> None:
    """JSON logs. Every line carries run_id once it is bound."""
    logging.basicConfig(format="%(message)s", level=level)
    structlog.configure(processors=[
        structlog.contextvars.merge_contextvars,          # adds run_id etc. to every line
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ])
    # Not in S4.1 (D11): our modules log with the standard `logging` library, which the
    # structlog config above doesn't touch. Give the root handler the JSON formatter too, so
    # those lines come out as JSON with run_id as well (used by the W7 worker).
    for h in logging.getLogger().handlers:
        h.setFormatter(json_formatter())

# usage, once at the start of a run:
#   structlog.contextvars.bind_contextvars(run_id=run_id, user_id=user_id)
#   log = structlog.get_logger(); log.info("run_started", question_len=len(q))


def json_formatter() -> logging.Formatter:
    """Not in S4.1 (D11): a `logging` formatter that renders each record as one JSON object,
    using the same structlog processors as above. `logging.getLogger(__name__).info(...)` in
    any module then becomes e.g.
      {"event": "verify c1: supported ...", "run_id": "beae0d41", "logger": "...", "level": "info", ...}
    - merge_contextvars: run_id (bound once per run) goes on every line, also from parallel tasks,
      because asyncio tasks and LangGraph nodes copy the context they were started from;
    - ExtraAdder: fields passed as log.info(..., extra={"agent": ...}) become JSON keys."""
    return structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.stdlib.ExtraAdder(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.format_exc_info,          # a traceback becomes an "exception" string
            _drop_text_formatter_fields,
        ],
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.JSONRenderer(ensure_ascii=False)],   # ▶ stays ▶, not \u25b6
    )


def _drop_text_formatter_fields(logger, method_name, event_dict):
    """When the readable-text handler formats a record first, it stores `message` and `asctime`
    on it, and ExtraAdder would copy them as if they were extra= fields. They repeat "event"
    and "timestamp", so drop them."""
    event_dict.pop("message", None)
    event_dict.pop("asctime", None)
    return event_dict
