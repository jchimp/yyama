"""Search Hugging Face and list the files of a repository (`search` and `repo`).

These are the plain functions that the commands and the TUI call.
"""

from yyama.core.errors import YyamaError
from yyama.core.model_ref import parse_model_ref
from yyama.hf.files import RepoEntry, group_repo_files
from yyama.hf.model import DEFAULT_SEARCH_LIMIT, MAX_SEARCH_LIMIT, HubClient, SearchHit


def search_repos(
    client: HubClient, query: str, limit: int = DEFAULT_SEARCH_LIMIT
) -> list[SearchHit]:
    """Search for GGUF repositories, most downloaded first.

    Args:
        client: The Hugging Face client.
        query: The search text, for example `qwen3 4b`.
        limit: The number of results, 1 to 100.

    Raises:
        YyamaError: The limit is out of range, or the request failed.
    """
    if limit < 1 or limit > MAX_SEARCH_LIMIT:
        raise YyamaError(f"The limit must be a whole number from 1 to {MAX_SEARCH_LIMIT}.")
    return client.search(query, limit)


def list_repo_entries(client: HubClient, repo: str) -> tuple[str, list[RepoEntry]]:
    """List the GGUF files of a repository: split parts as one entry, projectors marked.

    Args:
        client: The Hugging Face client.
        repo: `user/repo`.

    Returns:
        The repository name and its entries, sorted by path.

    Raises:
        YyamaError: The name is not `user/repo`, has a quantization, or the request failed.
    """
    ref = parse_model_ref(repo)
    if ref.quant is not None:
        raise YyamaError(f"Give the repository with no quantization: '{ref.repo}'.")
    return ref.repo, group_repo_files(client.list_files(ref.repo))
