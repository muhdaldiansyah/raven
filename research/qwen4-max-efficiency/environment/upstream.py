"""Print a fresh public-source snapshot without modifying the frozen evidence."""
import concurrent.futures
import json
import urllib.request
from pathlib import Path

directory = Path(__file__).parent
urls = json.loads((directory / "upstream.json").read_text())["urls"]
pulls = json.loads((directory / "pulls.json").read_text())
fields = ("sha", "updated_at", "state", "closed_at", "merged_at", "tag_name",
          "published_at", "lastModified", "html_url", "title")


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            data = json.load(response)
    except (OSError, ValueError) as error:
        return str(error)
    if "items" in data:
        return [
            (v["number"], v["title"], v.get("pull_request", {}).get("merged_at") or v["state"])
            for v in data["items"]
        ]
    result = {key: data[key] for key in fields if key in data}
    if "head" in data:
        result["head"] = data["head"]["sha"]
        if data.get("merged_at"):
            result["merge_sha"] = data["merge_commit_sha"]
    if "siblings" in data:
        result["mtp"] = [i["rfilename"] for i in data["siblings"] if "mtp" in i["rfilename"]]
    return result


if __name__ == "__main__":
    for number in pulls:
        urls[f"pulls/{number}"] = f"https://api.github.com/repos/ggml-org/llama.cpp/pulls/{number}"
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results = dict(zip(urls, pool.map(fetch, urls.values())))
    print(json.dumps({"urls": urls, "data": results}, indent=2))
