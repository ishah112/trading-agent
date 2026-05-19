"""Smoke test: verify market data, local portfolio, and LLM gateway connection."""

import httpx
import anthropic

from core.config import Config
from core.broker import get_price
from data.knowledge import init_db


def main() -> None:
    config = Config.from_env()

    # 1. Knowledge DB
    init_db()
    print("Knowledge DB initialized.\n")

    # 2. Local portfolio
    broker = config.create_broker()
    account = broker.get_account()
    print(f"Equity:       ${account.equity:,.2f}")
    print(f"Cash:         ${account.cash:,.2f}")
    print(f"Buying power: ${account.buying_power:,.2f}")
    print(f"Positions:    {len(account.positions)}")

    # 3. Market data
    print("\nFetching live prices...")
    for symbol in ["AAPL", "GOOGL", "MSFT"]:
        price = get_price(symbol)
        print(f"  {symbol}: ${price}")

    # 4. LLM gateway
    print("\nTesting LLM gateway...")
    http_client = httpx.Client(verify=config.ca_bundle)
    client = anthropic.Anthropic(
        base_url=config.llm_gateway_url,
        api_key=config.llm_auth_token,
        http_client=http_client,
    )
    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=50,
        messages=[{"role": "user", "content": "Say 'connection successful' and nothing else."}],
    )
    print(f"  LLM response: {response.content[0].text}")

    print("\nAll systems go.")


if __name__ == "__main__":
    main()
