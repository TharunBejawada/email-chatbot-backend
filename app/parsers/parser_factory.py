from .regex_parser import RegexParser
from .openai_parser import OpenAIParser

class ParserFactory:
    @staticmethod
    def get_parser(parser_type="regex"):
        if parser_type == "regex":
            return RegexParser()
        elif parser_type == "openai":
            return OpenAIParser()
        else:
            raise ValueError("Unknown parser type")
