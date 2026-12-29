"""Unit tests for agent.py and FinancialAgent."""

from unittest.mock import MagicMock

from agent import FinancialAgent


def test_agent_no_model_client():
    agent = FinancialAgent(model_client=None)
    response = agent.run("Show my portfolios")
    assert "No model client provided" in response


def test_agent_text_response():
    mock_client = MagicMock()
    mock_msg = MagicMock()
    mock_msg.tool_calls = None
    mock_msg.content = "Here is financial advice."
    mock_client.generate_response.return_value = mock_msg

    agent = FinancialAgent(model_client=mock_client)
    res = agent.run("What is Apple's price?")
    assert res == "Here is financial advice."


def test_agent_tool_call_execution():
    mock_client = MagicMock()
    mock_msg = MagicMock()

    mock_tool_call = MagicMock()
    mock_tool_call.function.name = "list_portfolios"
    mock_tool_call.function.arguments = "{}"
    mock_msg.tool_calls = [mock_tool_call]
    mock_client.generate_response.return_value = mock_msg

    agent = FinancialAgent(model_client=mock_client)
    res = agent.run("List my portfolios")
    assert "Available portfolios" in res or "No portfolios found" in res


def test_local_portfolio_copilot_and_default_agent(monkeypatch):
    import pandas as pd

    from agent import FinancialAgent, LocalPortfolioCopilot, create_default_agent

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)

    df = pd.DataFrame(
        [
            {
                "Company": "Wheaton Precious Metals",
                "Yahoo Symbol": "WPM",
                "Mining Lifecycle": "Royalty & Streaming",
                "Commodity": "Gold",
                "Jurisdiction": "Global / Multi",
                "Jurisdiction Tier": "Tier 1 (Low Risk)",
                "Buy Score": 84,
                "Δ Score": 9,
                "Δ Price (%)": 4.2,
                "Score Change": "New Top Opp",
                "Dilution Risk": "Low (Cash Flow +)",
                "Metal Divergence": "Lagging Metal (Setup)",
                "Metal Benchmark": "GC=F",
                "vs Metal 3M (%)": -6.2,
                "Cash Runway (Mos)": pd.NA,
                "Share Dilution 1Y (%)": 0.4,
                "Burn Trend": "Cash Flow +",
                "Insider Signal": "Strong Buying",
                "Insider Net Shares (6M)": 45000,
                "Currency": "USD",
                "Price": 60.0,
                "Price (EUR)": 55.0,
                "Status": "OK",
            }
        ]
    )

    agent, mode = create_default_agent(analysis_df=df)
    assert "Local Copilot" in mode
    assert isinstance(agent.model_client, LocalPortfolioCopilot)

    lag_reply = agent.run("Show lagging catch-up setups", analysis_df=df)
    assert "Wheaton Precious Metals" in lag_reply

    insider_reply = agent.run("Which stocks have insider buying?", analysis_df=df)
    assert "Strong Buying" in insider_reply

    deploy_reply = agent.run("Where should I deploy €1000?", analysis_df=df)
    assert "€1,000.00" in deploy_reply

    change_reply = agent.run("What changed since last scan?", analysis_df=df)
    assert "Wheaton Precious Metals" in change_reply
    assert "+9" in change_reply

    jur_reply = agent.run("Compare Tier 1 vs Tier 3 jurisdictions", analysis_df=df)
    assert "Tier 1" in jur_reply

    # Multi-turn generate_chat loop
    class _FakeChatClient:
        def __init__(self, responses):
            self._responses = list(responses)
            self.calls = 0

        def generate_chat(self, messages, tools):
            self.calls += 1
            return self._responses.pop(0)

    tool_call = MagicMock()
    tool_call.id = "call_1"
    tool_call.function.name = "list_portfolios"
    tool_call.function.arguments = "{}"

    msg1 = MagicMock()
    msg1.tool_calls = [tool_call]
    msg1.content = ""

    msg2 = MagicMock()
    msg2.tool_calls = None
    msg2.content = "Synthesized final portfolio answer."

    chat_client = _FakeChatClient([msg1, msg2])
    chat_agent = FinancialAgent(model_client=chat_client)
    res = chat_agent.run("List portfolios")
    assert res == "Synthesized final portfolio answer."
    assert chat_client.calls == 2
