import logging

from agent.logger import _BackendLogHandler


def test_backend_log_handler_ships_warning_with_extra():
    shipped = []

    handler = _BackendLogHandler(sender=shipped.append, level=logging.WARNING)
    logger = logging.getLogger("test.log_shipping")
    original_handlers = logger.handlers[:]
    original_level = logger.level
    original_propagate = logger.propagate

    try:
        logger.handlers = [handler]
        logger.setLevel(logging.DEBUG)
        logger.propagate = False

        logger.warning("MySQL auth failure", extra={"error_code": 1045})

        assert len(shipped) == 1
        payload = shipped[0]
        assert payload["level"] == "WARNING"
        assert payload["logger"] == "test.log_shipping"
        assert payload["message"] == "MySQL auth failure"
        assert payload["error_code"] == 1045
        assert "timestamp" in payload
        assert payload["funcName"] == "test_backend_log_handler_ships_warning_with_extra"
    finally:
        logger.handlers = original_handlers
        logger.setLevel(original_level)
        logger.propagate = original_propagate


def test_backend_log_handler_respects_level_threshold():
    shipped = []

    handler = _BackendLogHandler(sender=shipped.append, level=logging.WARNING)
    logger = logging.getLogger("test.log_shipping.level")
    original_handlers = logger.handlers[:]
    original_level = logger.level
    original_propagate = logger.propagate

    try:
        logger.handlers = [handler]
        logger.setLevel(logging.DEBUG)
        logger.propagate = False

        logger.info("ignore me")
        logger.warning("ship me")

        assert len(shipped) == 1
        assert shipped[0]["message"] == "ship me"
    finally:
        logger.handlers = original_handlers
        logger.setLevel(original_level)
        logger.propagate = original_propagate
