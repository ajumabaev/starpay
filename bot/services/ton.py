import logging
import asyncio

logger = logging.getLogger(__name__)

class TonService:
    def __init__(self):
        self.balance = 50.0 # Mock balance in TON

    async def check_balance(self) -> float:
        """
        Check current wallet balance.
        """
        # In real impl, check via TonAPI or similar
        return self.balance

    async def send_ton(self, amount: float, address: str):
        """
        Send TON to an address (e.g. for payment confirmation).
        """
        if self.balance < amount:
            raise ValueError("error.insufficient_funds")
        
        logger.info(f"TonService: Sending {amount} TON to {address}...")
        await asyncio.sleep(1)
        self.balance -= amount
        logger.info(f"TonService: Sent. New balance: {self.balance} TON")

ton_service = TonService()
