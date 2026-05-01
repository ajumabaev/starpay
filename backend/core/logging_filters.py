import logging
import re

class SensitiveDataFilter(logging.Filter):
    """
    Filter to mask sensitive data in log messages.
    Masks: credit cards, phone numbers, JWT tokens, OTP codes, API keys, session IDs, and other PII.
    """
    # Credit card: XXXX-XXXX-XXXX-XXXX or similar
    CARD_PATTERN = re.compile(r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b')
    
    # Phone numbers: +1234567890, +123-456-7890, (123) 456-7890, etc.
    PHONE_PATTERN = re.compile(r'\+?(?:\d{1,3}[-.\s]?)?\(?\d{1,4}\)?[-.\s]?\d{1,4}[-.\s]?\d{1,9}\b')
    
    # JWT tokens: eyJXXXX.eyJXXXX.XXXXX
    JWT_PATTERN = re.compile(r'eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+')
    
    # OTP/Authentication codes: 4-8 digit codes
    OTP_PATTERN = re.compile(r'\b(?:code|otp|password):?\s*["\']?(\d{4,8})["\']?\b', re.IGNORECASE)
    
    # API keys and tokens in common patterns
    API_KEY_PATTERN = re.compile(
        r'(?:api[_-]?key|apikey|token|secret|password|pwd|passwd|auth)["\']?\s*[:=]\s*["\']?([a-zA-Z0-9_\-]+)["\']?',
        re.IGNORECASE
    )
    
    # Session IDs: long alphanumeric strings
    SESSION_PATTERN = re.compile(r'(?:session[_-]?(?:id|key)|sessionid)["\']?\s*[:=]\s*["\']?([a-f0-9]{20,})["\']?', re.IGNORECASE)
    
    # Bearer tokens in headers
    BEARER_PATTERN = re.compile(r'Bearer\s+([a-zA-Z0-9_\-\.]+)', re.IGNORECASE)

    # Python object reprs: <Foo object at 0x...>
    OBJECT_REPR_PATTERN = re.compile(r'<[^>]+ object at 0x[0-9a-fA-F]+>')

    # Common UI selectors that reveal implementation details
    SELECTOR_PATTERN = re.compile(r"(?:button|input|a):has-text\([^\)]*\)|input\[[^\]]+\]", re.IGNORECASE)

    # URLs often include sensitive query parameters or internal endpoints
    URL_PATTERN = re.compile(r'https?://[^\s\]\)\"\']+')

    # Internal/public identifiers in logs
    ID_PATTERN = re.compile(r'\b(?:telegram_id|user_id|order_id|account_id|chat_id|fragment_account_id)\s*[=:]?\s*\d+\b', re.IGNORECASE)
    
    def filter(self, record):
        if hasattr(record, 'msg'):
            try:
                msg = record.getMessage()
            except Exception:
                msg = str(record.msg)
            
            # Mask credit cards
            msg = self.CARD_PATTERN.sub('****-****-****-****', msg)
            
            # Mask phone numbers (but preserve format)
            msg = self.PHONE_PATTERN.sub('****-****-****', msg)
            
            # Mask JWT tokens
            msg = self.JWT_PATTERN.sub('eyJ[REDACTED].[REDACTED].[REDACTED]', msg)
            
            # Mask OTP codes
            msg = self.OTP_PATTERN.sub('[REDACTED]', msg)
            msg = re.sub(r'(?:code|otp|password|passwd|pwd)[\s:]*\d{4,8}', '[REDACTED]', msg, flags=re.IGNORECASE)
            
            # Mask API keys and secrets
            msg = re.sub(
                r'((?:api[_-]?key|apikey|secret|password|token|auth)["\']?\s*[:=]\s*)["\']?[a-zA-Z0-9_\-\.]{8,}["\']?',
                r'\1[REDACTED]',
                msg,
                flags=re.IGNORECASE
            )
            
            # Mask Bearer tokens
            msg = self.BEARER_PATTERN.sub(r'Bearer [REDACTED]', msg)
            
            # Mask session IDs and other long hex strings that look like tokens
            msg = re.sub(r'\b[a-f0-9]{32,}\b', '[REDACTED_HEX]', msg)

            # Remove object reprs, raw selectors, URLs and numeric identifiers
            msg = self.OBJECT_REPR_PATTERN.sub('[OBJECT]', msg)
            msg = self.SELECTOR_PATTERN.sub('[SELECTOR]', msg)
            msg = self.URL_PATTERN.sub('[URL]', msg)
            msg = self.ID_PATTERN.sub('[REDACTED_ID]', msg)
            
            record.msg = msg
            record.args = ()
        
        return True