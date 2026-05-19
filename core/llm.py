import httpx
import anthropic

from core.config import Config

DEFAULT_MODEL = "claude-sonnet-4-6"


def get_client(config: Config) -> anthropic.Anthropic:
    return anthropic.Anthropic(
        base_url=config.llm_gateway_url,
        api_key=config.llm_auth_token,
        http_client=httpx.Client(verify=config.ca_bundle),
    )
