"""Text I/O for synthetic fixtures only. Use bytes for exact or intentionally invalid inputs."""


def read_utf8(path):
    return path.read_text(encoding='utf-8')


def write_utf8(path, text):
    # Avoid OS newline translation. Deliberate CRLF within a CSV value is data.
    with path.open('w', encoding='utf-8', newline='\n') as stream:
        return stream.write(text)
