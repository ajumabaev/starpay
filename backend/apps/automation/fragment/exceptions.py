class FragmentError(Exception):
    """Base class for Fragment-related errors."""
    pass

class FragmentAuthError(FragmentError):
    """Raised when Fragment authentication fails."""
    pass

class FragmentConnectionError(FragmentError):
    """Raised when there is a connection issue with Fragment."""
    pass

class InsufficientBalanceError(FragmentError):
    """Raised when the Fragment wallet has insufficient balance to buy stars."""
    pass
