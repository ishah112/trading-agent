from dataclasses import dataclass
from os import environ

from dotenv import load_dotenv

DEFAULT_CA_BUNDLE = "/Users/isha.shah/.devbar/certs/corporate-ca-bundle.pem"


@dataclass(frozen=True)
class Config:
    llm_gateway_url: str
    llm_auth_token: str
    fred_api_key: str = ""
    fmp_api_key: str = ""
    broker_type: str = "paper"
    ca_bundle: str = DEFAULT_CA_BUNDLE
    starting_cash: float = 100_000.0
    alpaca_api_key: str = ""
    alpaca_secret_key: str = ""
    debug: bool = True

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        return cls(
            llm_gateway_url=environ["LLM_GATEWAY_URL"],
            llm_auth_token=environ["LLM_AUTH_TOKEN"],
            fred_api_key=environ.get("FRED_API_KEY", ""),
            fmp_api_key=environ.get("FMP_API_KEY", ""),
            broker_type=environ.get("BROKER", "paper"),
            ca_bundle=environ.get("CA_BUNDLE", DEFAULT_CA_BUNDLE),
            alpaca_api_key=environ.get("ALPACA_API_KEY", ""),
            alpaca_secret_key=environ.get("ALPACA_SECRET_KEY", ""),
            debug=environ.get("DEBUG", "true").lower() == "true",
        )

    def create_broker(self):
        from core.broker import BaseBroker
        if self.broker_type == "alpaca":
            from core.broker_alpaca import AlpacaBroker
            return AlpacaBroker(
                api_key=self.alpaca_api_key,
                secret_key=self.alpaca_secret_key,
                paper=True,
            )
        from core.broker_paper import PaperBroker
        return PaperBroker(starting_cash=self.starting_cash)
