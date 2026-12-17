class VariableRegistry:
    """Manages globally declared Python variables corresponding to visual Var blocks."""
    _variables = {}

    @classmethod
    def register(cls, name: str, var_type: str = "any"):
        if name not in cls._variables:
            cls._variables[name] = {"type": var_type}

    @classmethod
    def get(cls, name: str) -> dict:
        return cls._variables.get(name)

    @classmethod
    def get_all(cls) -> dict:
        return cls._variables

    @classmethod
    def clear(cls):
        cls._variables.clear()
