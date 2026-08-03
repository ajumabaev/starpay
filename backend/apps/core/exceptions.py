class ClientError(Exception):
    def __init__(self, code: str, client_message: str, status_code: int = 400):
        self.code = code
        self.client_message = client_message
        self.status_code = status_code
        super().__init__(client_message)
