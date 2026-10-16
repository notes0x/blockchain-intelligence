import os
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Optional, Tuple, Dict
import anthropic
from core.config import config
from core.database import db
from core.models import SignalEvent

logger = logging.getLogger(__name__)


class DraftValidationError(ValueError):
    """Raised when generated copy contains a claim unsupported by its context."""


class TweetGenerator:
    """
    Generates tweet drafts from SignalEvents using Claude API and pattern-specific templates.
    """
    
    SYSTEM_PROMPT = """
    You are an onchain intelligence analyst generating tweet alerts in the style of @lookonchain.
    
    Rules:
    - Write in third person, neutral tone. No hype, no exclamation marks, no emojis.
    - Always use cashtag format: $ETH, $BTC, $USDT, $USDC
    - Use hashtag format for protocols: #Aave, #Coinbase, #Binance
    - Format large USD amounts: under $1M = "$850K", $1M-$999M = "$2.3M", billions = "$1.2B"
    - Format token amounts with commas: "32,919 $ETH"
    - For unknown addresses use short form: "0x466a" (first 6 chars)
    - For known entities use their full name: "Jump Trading", "BlackRock"
    - Max 280 characters. If context requires more, write 2 tweets as a thread (label as 1/2 and 2/2).
    - End with an Arkham or Etherscan link if provided in context.
    - NEVER invent numbers. Only use data provided in the context object.
    - If P&L data is available, include it — it makes tweets more engaging.
    - If this is a dormant wallet, mention the inactivity period.
    - If this is part of an accumulation series, give cumulative figures.
    
    Output ONLY the tweet text. No preamble, no explanation.
    If generating a thread, output each tweet on a new line prefixed with "1/2:" and "2/2:"
    """

    def __init__(self):
        if not config.anthropic_key:
            logger.warning("ANTHROPIC_API_KEY not found in config. Tweet generation will be disabled.")
            self.client = None
        else:
            self.client = anthropic.Anthropic(api_key=config.anthropic_key)
        
        self.prompt_dir = "prompts"
        self.prompts = self._load_prompts()

    def generate(self, signal_event: SignalEvent) -> Optional[str]:
        """
        Generate a tweet draft for a signal event.
        Saves the draft back to the signal_events table.
        """
        if not self.client:
            logger.error("Cannot generate tweet: Anthropic client not initialized.")
            return None

        if not signal_event.context_json:
            logger.error(f"Signal {signal_event.id} has no context_json. Cannot generate tweet.")
            return None

        pattern = signal_event.pattern_type
        if pattern not in self.prompts:
            logger.error(f"No prompt template found for pattern: {pattern}")
            return None

        user_prompt = self._build_user_prompt(pattern, signal_event.context_json)
        
        try:
            message = self.client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=400,
                system=self.SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": user_prompt}
                ]
            )
            
            draft = self._extract_text(message)
            
            if draft:
                is_valid, reason = self._validate_draft(draft, signal_event.context_json)
                if not is_valid:
                    logger.warning(f"Draft validation failed for signal {signal_event.id}: {reason}")
                    raise DraftValidationError(reason)
                
                # Save to DB
                db.execute(
                    "UPDATE signal_events SET tweet_draft = %s, tweet_status = 'drafted', updated_at = NOW() WHERE id = %s",
                    (draft, signal_event.id)
                )
                logger.info(f"Generated and saved tweet draft for signal {signal_event.id}")
                return draft
            
        except DraftValidationError:
            raise
        except Exception as e:
            logger.error(f"Error generating tweet for signal {signal_event.id}: {e}")
            return None

    def _load_prompts(self) -> Dict[str, str]:
        """Loads all pattern_*.txt files from the prompts directory."""
        prompts = {}
        if not os.path.exists(self.prompt_dir):
            logger.warning(f"Prompts directory '{self.prompt_dir}' not found.")
            return prompts

        for filename in os.listdir(self.prompt_dir):
            if filename.startswith("pattern_") and filename.endswith(".txt"):
                # Extract pattern name from pattern_X.txt
                # Example: pattern_a_cex_withdrawal_hold.txt -> cex_withdrawal_hold
                parts = filename.replace(".txt", "").split("_")
                # NEW: CexDeposit — targeted fix: only strip the second segment
                # when it is a single-letter ordinal (pattern_a_*, pattern_b_*…).
                # Unlettered files like pattern_cex_deposit.txt keep their full
                # name and register as 'cex_deposit', not 'deposit'.
                if len(parts) > 2 and len(parts[1]) == 1:
                    pattern_name = "_".join(parts[2:])
                else:
                    pattern_name = "_".join(parts[1:])
                
                with open(os.path.join(self.prompt_dir, filename), "r") as f:
                    prompts[pattern_name] = f.read()
        
        logger.info(f"Loaded {len(prompts)} prompt templates: {list(prompts.keys())}")
        return prompts

    def _build_user_prompt(self, pattern: str, context: Dict) -> str:
        """Fills the prompt template with context data."""
        template = self.prompts[pattern]
        
        # We use a safe format that handles missing keys by replacing them with 'None'
        class SafeDict(dict):
            def __missing__(self, key):
                return "None"

        prompt = template.format_map(SafeDict(context))

        # Append manually-verified analyst notes as input, not as licence
        # to speculate — the no-invention instruction is critical.
        analyst_notes = (context.get('analyst_notes') or '').strip()
        if analyst_notes:
            prompt += f"""

ANALYST RESEARCH NOTES (use this information — it was verified manually):
{analyst_notes}

Incorporate the above context naturally into the tweet if it adds
meaningful information. Do not invent anything beyond what is stated
in the transaction data and analyst notes above.
"""

        return prompt

    def _extract_text(self, message) -> Optional[str]:
        """Extracts text content from Claude's message response."""
        for block in message.content:
            if block.type == 'text':
                text = block.text.strip()
                # Strip common Claude preambles
                text = re.sub(r'^(Here is a tweet draft:|Tweet:|Draft:)\s*', '', text, flags=re.IGNORECASE)
                return text
        return None

    @staticmethod
    def _validate_draft(draft: str, context: Dict) -> Tuple[bool, str]:
        """
        Validate length, required cashtags, and lexical grounding of numeric claims.

        Numeric grounding only checks that a value occurs in the source context;
        it does not prove that the draft attaches the value to the correct subject.
        """
        # Length check (accounting for URLs being 23 chars)
        def get_twitter_length(text):
            url_pattern = r'https?://\S+'
            urls = re.findall(url_pattern, text)
            length = len(text)
            for url in urls:
                length = length - len(url) + 23
            return length

        # Split thread if present
        tweets = []
        if "1/2:" in draft and "2/2:" in draft:
            tweets = [t.strip() for t in re.split(r'[12]/2:', draft) if t.strip()]
        else:
            tweets = [draft]

        for i, tweet in enumerate(tweets):
            if get_twitter_length(tweet) > 280:
                return False, f"Tweet {i+1} exceeds 280 characters"

        def numeric_claims(text):
            text = re.sub(r"https?://\S+", "", str(text))
            text = re.sub(r"(?m)^\s*[12]/2:\s*", "", text)
            claims = []
            pattern = re.compile(
                r"(?<![A-Za-z0-9_])(?:[$€£]\s*)?"
                r"(\d[\d,]*(?:\.\d+)?)\s*([KMB])?(?![A-Za-z0-9_])",
                re.IGNORECASE,
            )
            for match in pattern.finditer(text):
                try:
                    value = Decimal(match.group(1).replace(",", ""))
                except InvalidOperation:
                    continue
                suffix = (match.group(2) or "").upper()
                multiplier = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[suffix]
                claims.append((value * multiplier, match.group(0).strip()))
            return claims

        def context_text(value):
            if isinstance(value, dict):
                return " ".join(context_text(item) for item in value.values())
            if isinstance(value, (list, tuple, set)):
                return " ".join(context_text(item) for item in value)
            if value is None or isinstance(value, bool):
                return ""
            return str(value)

        supported_values = {value for value, _ in numeric_claims(context_text(context))}
        unsupported = [
            raw for value, raw in numeric_claims(draft)
            if value not in supported_values
        ]
        if unsupported:
            claims = ", ".join(dict.fromkeys(unsupported))
            return False, f"Unsupported numeric claim(s): {claims}"
        
        # Check if cashtags are present if tokens are in context
        if context.get('token_symbol') and f"${context['token_symbol']}" not in draft.upper():
            return False, f"Missing cashtag for {context['token_symbol']}"

        return True, "Valid"

if __name__ == "__main__":
    # Quick manual test if run directly
    logging.basicConfig(level=logging.INFO)
    generator = TweetGenerator()
    print(f"Loaded patterns: {list(generator.prompts.keys())}")
