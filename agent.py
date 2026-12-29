import json
import logging
import os
import re
from typing import Any

import pandas as pd

import portfolio_manager as pm
from financial_analyzer import (
    calculate_capital_allocation_plan,
    get_precious_metals_macro,
)
from tools import (
    format_opportunities_summary,
    get_analysis_for_ticker,
    get_macro_pulse_summary,
    get_market_search,
    get_portfolio_info,
    list_portfolios,
    remove_ticker_from_portfolio,
    run_bulk_analysis,
    screen_buying_opportunities,
)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


class OpenAIClient:
    """Client for Gemini (OpenAI-compatible endpoint) or local/custom OpenAI-compatible APIs."""

    def __init__(
        self,
        api_key: str,
        base_url: str | None = GEMINI_OPENAI_BASE_URL,
        model: str = DEFAULT_GEMINI_MODEL,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        import openai

        self.client = openai.OpenAI(api_key=self.api_key, base_url=base_url)

    def generate_chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> Any:
        """Execute a chat completion round with full message history and tools."""
        tools_def: Any = [{"type": t["type"], "function": t["function"]} for t in tools]
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=tools_def,
            tool_choice="auto",
        )
        return response.choices[0].message

    def generate_response(self, prompt: str, tools: list[dict[str, Any]]) -> Any:
        """
        Generates a response by executing a single chat completion round.
        """
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are a precious-metals and equity research assistant. "
                    f"Available Tools: {json.dumps([t['function'] for t in tools], default=str)}"
                ),
            },
            {"role": "user", "content": prompt},
        ]
        return self.generate_chat(messages, tools)


class LocalPortfolioCopilot:
    """
    Zero-cost deterministic copilot that answers precious-metals, dilution,
    insider-buying, macro-ratio, and capital-allocation questions using local
    analyzed portfolio data and live Yahoo Finance benchmarks (no paid LLM required).
    """

    def __init__(
        self,
        analysis_df: pd.DataFrame | None = None,
        macro_fetcher=get_precious_metals_macro,
    ):
        self.analysis_df = analysis_df
        self.macro_fetcher = macro_fetcher

    def answer(
        self,
        user_input: str,
        current_portfolio: str | None = None,
        analysis_df: pd.DataFrame | None = None,
    ) -> str:
        q = (user_input or "").strip().lower()
        df = analysis_df if analysis_df is not None else self.analysis_df

        if any(k in q for k in ("macro", "gold/silver", "gsr", "spot", "gdx", "sil")):
            macro = self.macro_fetcher()
            by_sym = macro.get("by_symbol", {})
            ratios = macro.get("ratios", {})
            signals = macro.get("signals", [])
            lines = ["**Precious Metals Macro Pulse:**"]
            for sym in ("GC=F", "SI=F", "PL=F", "GDX", "SIL", "DX-Y.NYB"):
                b = by_sym.get(sym, {})
                if b.get("status") == "OK":
                    lines.append(
                        f"- **{b.get('name')}** (`{sym}`): `${b.get('price')}` "
                        f"| 1M: `{b.get('chg_1m_pct')}%` | Trend: `{b.get('trend')}`"
                    )
            if "gold_silver_ratio" in ratios:
                lines.append(
                    f"- **Gold/Silver Ratio**: `{ratios['gold_silver_ratio']}x` ({ratios.get('gsr_signal', '')})"
                )
            if "gdx_gold_1m_spread" in ratios:
                lines.append(f"- **GDX vs Gold (1M)**: `{ratios['gdx_gold_1m_spread']}%`")
            if "sil_silver_1m_spread" in ratios:
                lines.append(f"- **SIL vs Silver (1M)**: `{ratios['sil_silver_1m_spread']}%`")
            if signals:
                lines.append("\n**Key Cycle Signals:**\n" + "\n".join(f"- {s}" for s in signals))
            return "\n".join(lines)

        if df is None or df.empty:
            if current_portfolio:
                return (
                    f"Portfolio **{current_portfolio}** has not been analyzed yet in this session. "
                    "Click **Run Analysis** in the **Analysis** tab first so I can screen your holdings, "
                    "or ask me about the **Precious Metals Macro Pulse**."
                )
            return (
                "No portfolio analysis is loaded yet. Select a portfolio and click **Run Analysis**, "
                "or ask about **Macro Pulse / Gold-Silver ratio**."
            )

        ok_df = df[df["Status"] == "OK"].copy() if "Status" in df.columns else df.copy()
        if ok_df.empty:
            return "No valid analyzed stocks found in the current portfolio."

        if any(
            k in q
            for k in ("change", "since last", "delta", "mover", "history", "snapshot")
        ):
            if "Δ Score" in ok_df.columns:
                movers = ok_df.copy()
                movers["_ds"] = pd.to_numeric(movers["Δ Score"], errors="coerce")
                movers = movers.dropna(subset=["_ds"]).sort_values(
                    by="_ds", ascending=False
                )
                if not movers.empty:
                    lines = ["**Changes Since Last Saved Snapshot:**"]
                    for _, r in movers.head(6).iterrows():
                        lines.append(
                            f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): "
                            f"Score `{r['Buy Score']}/100` (`Δ {r['_ds']:+.0f}`) | "
                            f"Δ Price `{r.get('Δ Price (%)', 'N/A')}%` | {r.get('Score Change', '')}"
                        )
                    return "\n".join(lines)
            return "No prior snapshot comparison is available yet. Run analysis twice to track score changes."

        if (
            any(k in q for k in ("jurisdiction", "tier 1", "tier 3", "country"))
            and "Jurisdiction Tier" in ok_df.columns
        ):
            t1 = ok_df[ok_df["Jurisdiction Tier"] == "Tier 1 (Low Risk)"].sort_values(
                by="Buy Score", ascending=False
            )
            t3 = ok_df[ok_df["Jurisdiction Tier"] == "Tier 3 (Elevated)"]
            lines = []
            if not t1.empty:
                lines.append("**Top Tier 1 (Low-Risk Jurisdiction) Plays:**")
                for _, r in t1.head(6).iterrows():
                    lines.append(
                        f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): "
                        f"Score `{r.get('Buy Score')}/100` | {r.get('Jurisdiction', '')}"
                    )
            if not t3.empty:
                lines.append("\n**Tier 3 (Elevated Risk) Flags:**")
                for _, r in t3.head(6).iterrows():
                    lines.append(
                        f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): {r.get('Jurisdiction', '')}"
                    )
            return (
                "\n".join(lines)
                if lines
                else "No jurisdiction tier classifications available."
            )

        if any(k in q for k in ("deploy", "allocat", "invest", "€", "eur", "budget")):
            m = re.search(r"(\d[\d,\.]*)", q.replace(",", ""))
            amt = float(m.group(1)) if m else 1000.0
            tickers = (
                pm.load_portfolio(current_portfolio).get("tickers", [])
                if current_portfolio
                else []
            )
            plan_df, summary = calculate_capital_allocation_plan(
                ok_df, tickers, deploy_amount_eur=amt
            )
            top = plan_df[plan_df["Deploy (EUR)"] > 0].head(6)
            if top.empty:
                return "No low-dilution candidates currently qualify for capital deployment."
            lines = [f"**Suggested Deployment Plan for €{amt:,.0f}:**"]
            if summary.get("total_value_eur", 0) > 0:
                lines.append(
                    f"Tracked portfolio value: `€{summary['total_value_eur']:,.2f}`"
                )
            for _, r in top.iterrows():
                lines.append(
                    f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): "
                    f"**€{r['Deploy (EUR)']:,.2f}** (~{r['Est. Shares']} sh) | "
                    f"Score: `{r['Buy Score']}/100` | {r['Metal Divergence']}"
                )
            return "\n".join(lines)

        if any(k in q for k in ("dilution", "runway", "burn", "cash")):
            high_dil = ok_df[
                ok_df["Dilution Risk"].astype(str).str.startswith("High")
                | (pd.to_numeric(ok_df.get("Share Dilution 1Y (%)"), errors="coerce") > 20)
            ]
            safe_juniors = ok_df[
                ok_df["Mining Lifecycle"].isin(["Junior Explorer", "Developer"])
                & ~ok_df["Dilution Risk"].astype(str).str.startswith("High")
            ].sort_values(by="Buy Score", ascending=False)
            lines = []
            if not high_dil.empty:
                lines.append("**High Dilution / Runway Warnings:**")
                for _, r in high_dil.head(8).iterrows():
                    lines.append(
                        f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): "
                        f"Runway `{r.get('Cash Runway (Mos)', 'N/A')}m` | "
                        f"YoY Shares `{r.get('Share Dilution 1Y (%)', 'N/A')}%` | "
                        f"Burn `{r.get('Burn Trend', 'N/A')}`"
                    )
            if not safe_juniors.empty:
                lines.append("\n**Well-Funded Juniors & Developers:**")
                for _, r in safe_juniors.head(6).iterrows():
                    lines.append(
                        f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): "
                        f"Score `{r.get('Buy Score')}/100` | Runway `{r.get('Cash Runway (Mos)', 'N/A')}m` | "
                        f"Net Cash `{r.get('Net Cash Backing (%)', 'N/A')}%`"
                    )
            return "\n".join(lines) if lines else "No high-dilution warnings detected."

        if "insider" in q:
            ins = ok_df[
                ok_df.get("Insider Signal", pd.Series(dtype=str)).isin(
                    ["Strong Buying", "Net Buying"]
                )
            ].sort_values(by="Buy Score", ascending=False)
            if ins.empty:
                return "No stocks in the current analysis show 6M net insider open-market buying."
            lines = ["**Stocks with 6M Net Insider Buying:**"]
            for _, r in ins.head(8).iterrows():
                lines.append(
                    f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): "
                    f"`{r.get('Insider Signal')}` (Net `{r.get('Insider Net Shares (6M)', 'N/A')}` sh) | "
                    f"Score `{r.get('Buy Score')}/100`"
                )
            return "\n".join(lines)

        if any(k in q for k in ("lag", "catch-up", "catch up", "diverg")):
            lag = ok_df[ok_df.get("Metal Divergence") == "Lagging Metal (Setup)"].sort_values(
                by="Buy Score", ascending=False
            )
            if lag.empty:
                return "No low-dilution `Lagging Metal (Setup)` catch-up candidates currently flagged."
            lines = ["**Catch-Up Setups (Lagging Rising Spot Metal):**"]
            for _, r in lag.head(8).iterrows():
                lines.append(
                    f"- **{r['Company']}** (`{r['Yahoo Symbol']}`): "
                    f"`{r.get('vs Metal 3M (%)')}%` vs `{r.get('Metal Benchmark')}` | "
                    f"Score `{r.get('Buy Score')}/100` | {r.get('Commodity')}"
                )
            return "\n".join(lines)

        commodity_filter = ""
        for comm in ("Silver", "Gold", "PGM", "Copper", "Uranium"):
            if comm.lower() in q:
                commodity_filter = comm
                break

        return format_opportunities_summary(
            ok_df,
            portfolio_name=current_portfolio or "",
            commodity=commodity_filter,
            min_score=40 if commodity_filter else 60,
            exclude_high_dilution=True,
            limit=10,
        )


class FinancialAgent:
    def __init__(self, model_client=None):
        """
        Initialize the agent with a model client.
        """
        self.model_client = model_client
        # self.tools holds the full, detailed definitions used internally by our application.
        self.tools: list[dict[str, Any]] = [
            {
                "type": "function",
                "function": {
                    "name": "list_portfolios",
                    "description": "Returns a list of all available portfolio names.",
                    "parameters": {"type": "object", "properties": {}, "required": []},
                },
                "function_call": list_portfolios,
            },
            {
                "type": "function",
                "function": {
                    "name": "get_portfolio_info",
                    "description": "Returns the list of stocks currently in a portfolio.",
                    "parameters": {
                        "type": "object",
                        "properties": {"portfolio_name": {"type": "string"}},
                        "required": ["portfolio_name"],
                    },
                },
                "function_call": get_portfolio_info,
            },
            {
                "type": "function",
                "function": {
                    "name": "get_analysis_for_ticker",
                    "description": "Fetches financial metrics for a specific ticker (original_ticker, yahoo_symbol).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "ticker_tuple": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Tuple [original, yahoo]",
                            }
                        },
                        "required": ["ticker_tuple"],
                    },
                },
                "function_call": get_analysis_for_ticker,
            },
            {
                "type": "function",
                "function": {
                    "name": "remove_ticker_from_portfolio",
                    "description": "Removes a ticker from a portfolio.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "portfolio_name": {"type": "string"},
                            "yahoo_symbol": {"type": "string"},
                        },
                        "required": ["portfolio_name", "yahoo_symbol"],
                    },
                },
                "function_call": remove_ticker_from_portfolio,
            },
            {
                "type": "function",
                "function": {
                    "name": "get_market_search",
                    "description": "Searches Yahoo Finance for companies matching a query.",
                    "parameters": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    },
                },
                "function_call": get_market_search,
            },
            {
                "type": "function",
                "function": {
                    "name": "run_bulk_analysis",
                    "description": "Runs a full analysis on all tickers in a portfolio.",
                    "parameters": {
                        "type": "object",
                        "properties": {"portfolio_name": {"type": "string"}},
                        "required": ["portfolio_name"],
                    },
                },
                "function_call": run_bulk_analysis,
            },
            {
                "type": "function",
                "function": {
                    "name": "get_macro_pulse_summary",
                    "description": "Returns live precious metals spot prices, Gold/Silver ratio, and miners vs. metal spreads.",
                    "parameters": {"type": "object", "properties": {}, "required": []},
                },
                "function_call": get_macro_pulse_summary,
            },
            {
                "type": "function",
                "function": {
                    "name": "screen_buying_opportunities",
                    "description": "Screens a portfolio for buying opportunities by min Buy Score, commodity, and dilution safety.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "portfolio_name": {"type": "string"},
                            "commodity": {"type": "string"},
                            "min_score": {"type": "integer"},
                            "exclude_high_dilution": {"type": "boolean"},
                        },
                        "required": ["portfolio_name"],
                    },
                },
                "function_call": screen_buying_opportunities,
            },
        ]

    def _execute_tool_calls(self, tool_calls: list[Any]) -> list[tuple[Any, str]]:
        outputs: list[tuple[Any, str]] = []
        for tool_call in tool_calls:
            fn_name = tool_call.function.name
            try:
                fn_args = json.loads(tool_call.function.arguments or "{}")
            except json.JSONDecodeError:
                fn_args = {}

            tool_def = next(
                (t for t in self.tools if t["function"]["name"] == fn_name),
                None,
            )
            if not tool_def:
                outputs.append((tool_call, f"Tool {fn_name} not found."))
                continue

            fn = tool_def["function_call"]
            logger.info(f"Calling tool: {fn_name} with {fn_args}")
            try:
                result = fn(**fn_args)
                outputs.append((tool_call, str(result)))
            except Exception as e:
                logger.exception(f"Error calling {fn_name}")
                outputs.append((tool_call, f"Error calling {fn_name}: {e}"))
        return outputs

    def run(
        self,
        user_input: str,
        current_portfolio: str | None = None,
        analysis_df: pd.DataFrame | None = None,
    ) -> str:
        if not self.model_client:
            return "Error: No model client provided. Please configure an API key in the settings."

        if isinstance(self.model_client, LocalPortfolioCopilot):
            return self.model_client.answer(
                user_input, current_portfolio=current_portfolio, analysis_df=analysis_df
            )

        # Multi-turn tool-calling loop when client class defines generate_chat
        if callable(getattr(type(self.model_client), "generate_chat", None)):
            portfolio_hint = (
                f" Active portfolio: '{current_portfolio}'." if current_portfolio else ""
            )
            messages: list[dict[str, Any]] = [
                {
                    "role": "system",
                    "content": (
                        "You are an expert precious-metals and equity research assistant. "
                        "Use the provided tools to look up portfolios, live macro ratios, "
                        "cash runway, dilution, insider signals, and buying scores."
                        + portfolio_hint
                    ),
                },
                {"role": "user", "content": user_input},
            ]
            for _ in range(4):
                response = self.model_client.generate_chat(messages, self.tools)
                tool_calls = getattr(response, "tool_calls", None)
                if not tool_calls:
                    return getattr(response, "content", None) or str(response)

                messages.append(
                    {
                        "role": "assistant",
                        "content": getattr(response, "content", None) or "",
                        "tool_calls": [
                            {
                                "id": getattr(tc, "id", f"call_{idx}"),
                                "type": "function",
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments,
                                },
                            }
                            for idx, tc in enumerate(tool_calls)
                        ],
                    }
                )
                for idx, (tc, out) in enumerate(self._execute_tool_calls(tool_calls)):
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": getattr(tc, "id", f"call_{idx}"),
                            "content": out,
                        }
                    )
            return "Reached maximum tool iterations without a final response."

        # Single-turn legacy client path (e.g., mocked generate_response)
        response = self.model_client.generate_response(user_input, self.tools)
        if hasattr(response, "tool_calls") and response.tool_calls:
            return "\n\n".join(
                out for _, out in self._execute_tool_calls(response.tool_calls)
            )
        return getattr(response, "content", str(response))


def create_default_agent(
    analysis_df: pd.DataFrame | None = None,
    gemini_api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> tuple[FinancialAgent, str]:
    """
    Create a FinancialAgent preferring free/zero-cost backends:
    1. Gemini (via GEMINI_API_KEY / provided key) using Gemini's OpenAI-compatible endpoint
    2. Custom/local OpenAI-compatible endpoint (LLM_BASE_URL + optional LLM_API_KEY)
    3. LocalPortfolioCopilot (deterministic, zero-cost, offline fallback)
    Returns (agent, mode_label).
    """
    key = (gemini_api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
    custom_url = (base_url or os.environ.get("LLM_BASE_URL", "")).strip()
    custom_key = os.environ.get("LLM_API_KEY", "").strip()
    model_name = (
        model
        or os.environ.get("GEMINI_MODEL")
        or os.environ.get("LLM_MODEL")
        or DEFAULT_GEMINI_MODEL
    )

    if key:
        client = OpenAIClient(
            api_key=key,
            base_url=custom_url or GEMINI_OPENAI_BASE_URL,
            model=model_name,
        )
        return FinancialAgent(model_client=client), f"Gemini ({model_name})"

    if custom_url:
        client = OpenAIClient(
            api_key=custom_key or "local",
            base_url=custom_url,
            model=model_name,
        )
        return FinancialAgent(model_client=client), f"Local LLM ({model_name})"

    return FinancialAgent(
        model_client=LocalPortfolioCopilot(analysis_df=analysis_df)
    ), "Local Copilot (Free / Offline)"
