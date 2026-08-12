"""Exception hierarchy. Every failure mode is a distinct type so callers can
respond specifically. No error message ever contains the API key."""


class CFBDError(Exception):
    """Base for all errors raised by this package."""


class MissingCredentialError(CFBDError):
    """No API key could be resolved."""


class AuthenticationError(CFBDError):
    """The API rejected the key (HTTP 401). Not retryable."""


class RateLimitError(CFBDError):
    """HTTP 429 or a Cloudflare burst block. Retrying makes it worse."""


class QuotaExhaustedError(CFBDError):
    """Monthly call budget is spent or within the refusal threshold."""


class FeatureUnavailableError(CFBDError):
    """The endpoint requires a Patreon feature this key does not have."""


class UnknownEndpointError(CFBDError):
    """The endpoint is not in the generated catalog."""


class InvalidParameterError(CFBDError):
    """A parameter is not accepted by the endpoint, or a required one is absent."""


class UnknownTeamError(CFBDError):
    """A team name could not be resolved to a canonical school."""


class CallBudgetExceededError(CFBDError):
    """A single operation would spend more calls than its budget allows."""
