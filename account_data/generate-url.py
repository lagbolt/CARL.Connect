#
# Generate catalog URLs from BIDs or queries given on the command line, in a CSV file, or piped to stdin.
#
# Usage: python generate-url.py [-b <BID> | -i <file> | -q [<query> ...]] [-s] [-n <number>] [-c] [-e]
#
#        -b, --bid           Numeric BID to look up (ignores -s)
#        -i, --input         CSV file of BIDs (first column), or with -q, a text file of queries, one per line
#        -q, --query         One or more search queries to look up; with no value, read queries from -i or stdin
#        -n, --number        Number of hits to consider per query (default 1; requires -q)
#        -c, --confirm       Show each hit's title and author and ask whether to use it (requires -q; not with stdin)
#        -s, --skip-header   Skip the first row of CSV or stdin input (ignored with -b and inline -q)
#        -e, --examples      Show example commands and exit
#
# With neither -b, -i nor -q, reads CSV or one BID per line from stdin.
#
# Edited by Claude
# Version: 0.6.3  12/23/2026
# License: CC BY-NC-SA 4.0, https://creativecommons.org/licenses/by-nc-sa/4.0/
# Author: Graeme Williams
# carryonwilliams@gmail.com
#

import argparse
import csv
import sys
from contextlib import ExitStack
from pathlib import Path

from fcpl_shared.common import HTTP_HEADERS, create_resilient_session
from fcpl_shared.cli import run_cli
from fcpl_shared.search import HITS_PER_PAGE, search_request


EXAMPLES = """Examples for generate-url.py

Look up one BID:
  python generate-url.py -b 123456

Look up BIDs from a CSV file, skipping its header row:
  python generate-url.py -i bids.csv -s

Search for a title and show only the first hit:
  python generate-url.py -q "Tale of Two Cities"
(You can do this with any query, not just titles.)

Search for multiple titles, one after the other:
  python generate-url.py -q "Tale of Two Cities" "Emma"
(Again, you can use any queries, not just titles.)

Search for a title, show the first 3 hits, and choose one:
  python generate-url.py -q "Tale of Two Cities" -n 3 -c

Look up each title in a file (one title per line):
  python generate-url.py -i titles.txt -q

Same, with the titles piped in:
  cat titles.txt | python generate-url.py -q

Skip a header line in the input file:
  python generate-url.py -i titles.txt -q -s

Save the links to a file. Prompts and messages go to the screen, not the file:
  python generate-url.py -i bids.csv -s > links.txt

Notes:
  At the -c prompt: y uses the item, n shows the next hit, s skips to the next query, if any.
  -n and -c require -q.
  -b and -q can't be combined. -q with queries can't be combined with -i.
  -c can't be used with piped input.
"""


def resource_id_for_record(s, record):
    if record["preferredBidDbId"]:          # preferredBidDbId is always present, but can be empty
        return record["preferredBidDbId"]
    # This branch happens when the result has multiple formats or editions.
    iid_result = search_request(s, f"iid: {record['id']}", frbr_search=False)
    resource = iid_result["resources"][0]
    return resource["id"]


def get_resource_id_for_bid(s, bid: str) -> str|None:
    search_result = search_request(s, f"bid:{bid}")
    if ("trustedRecords" not in search_result) or (not search_result["trustedRecords"]):
        return None
    return resource_id_for_record(s, search_result["trustedRecords"][0])


def print_url(resource_id):
    print(f"https://catalog.fcpl.org/?section=resource&resourceid={resource_id}"
          "&currentIndex=0&view=fullDetailsDetailsTab", flush=True)


def ask_hit(record):
    print(f"{record['shortTitle']} by {record['shortAuthor']}", file=sys.stderr)
    print("Use this item? [y/n/s] ", file=sys.stderr, end="", flush=True)
    ch =input().strip().casefold()[0:1]
    while ch not in ("y", "n", "s"):
        print("Enter y to accept, n to reject, or s to skip to the next query, if any: ", 
              file=sys.stderr, end="", flush=True)
        ch =input().strip().casefold()[0:1]
    return ch


def process_query(s, query, count, confirm):
    search_result = search_request(s, query)
    records = search_result.get("trustedRecords") or []
    if len(records) < count:
        print(f"Query {query!r} returned {len(records)} hit(s), fewer than -n {count}; skipping.",
              file=sys.stderr)
        return
    hits = records[:count]
    if not confirm:
        for record in hits:
            print_url(resource_id_for_record(s, record))
        return
    for record in hits:
        answer = ask_hit(record)
        if answer == "y":
            print_url(resource_id_for_record(s, record))
            return
        if answer == "s":
            return
    print(f"No item confirmed for query {query!r}.", file=sys.stderr)


def read_bids(stream, parser, skip_header):
    try:
        reader = csv.reader(stream)
        if skip_header:
            next(reader, None)
        for row in reader:
            if not row:
                continue
            bid = row[0].strip().lstrip("\ufeff").strip()
            if not bid:
                continue
            yield bid
    except (OSError, ValueError, UnicodeError, csv.Error) as exc:
        parser.error(f"Cannot read CSV input: {exc}")


def read_queries(stream, parser, skip_header):
    try:
        lines = iter(stream)
        if skip_header:
            next(lines, None)
        for line in lines:
            query = line.strip()
            if query:
                yield query
    except (OSError, ValueError, UnicodeError) as exc:
        parser.error(f"Cannot read query input: {exc}")


def main():
    parser = argparse.ArgumentParser(
        description="Generate catalog URLs from a BID, a search query, or CSV/text input.",
        epilog="Run with -e to see example commands."
    )
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument("-b", "--bid", help="BID (bibliographic ID) to look up")
    source_group.add_argument("-i", "--input", help="CSV file of BIDs (BID in the first column), or with -q, a text file of queries, one per line")
    parser.add_argument(
        "-q", "--query", nargs="*", default=None,
        help="Search for one or more queries; with no value, read searches from -i or piped input",
    )
    parser.add_argument(
        "-n", "--number", type=int,
        help=f"How many search hits to consider per query, 1 to {HITS_PER_PAGE} (default 1; requires -q)",
    )
    parser.add_argument(
        "-c", "--confirm", action="store_true",
        help="Show each hit's title and author and ask whether to use it (requires -q; not with piped input)",
    )
    parser.add_argument(
        "-s", "--skip-header", action="store_true",
        help="Skip the first row (a header line) of input (ignored with -b and inline -q)",
    )
    parser.add_argument("-e", "--examples", action="store_true", help="Show example commands and exit")
    args = parser.parse_args()

    if args.examples:
        print(EXAMPLES)
        return

    query_mode = args.query is not None
    inline_queries = bool(args.query)
    if not query_mode and args.number is not None:
        parser.error("-n requires -q")
    if not query_mode and args.confirm:
        parser.error("-c requires -q")
    if query_mode and args.bid:
        parser.error("-q cannot be used with -b")
    if inline_queries and args.input:
        parser.error("-q with queries cannot be used with -i")

    count = 1
    if args.number is not None:
        if args.number < 1:
            parser.error("-n must be 1 or greater")
        if args.number > HITS_PER_PAGE:
            print(f"Warning: -n {args.number} exceeds the {HITS_PER_PAGE} results per page; "
                  f"using {HITS_PER_PAGE}.", file=sys.stderr)
            args.number = HITS_PER_PAGE
        count = args.number

    with ExitStack() as stack:
        if inline_queries:
            values = [q.strip() for q in args.query]
            if any(not q for q in values):
                parser.error("-q needs non-empty queries")
        elif args.bid:
            bid_text = args.bid.strip()
            if not (bid_text.isascii() and bid_text.isdecimal()):
                parser.error(f"BID must be numeric: {args.bid!r}")
            values = [bid_text]
        elif args.input:
            try:
                source = Path(args.input)
                if source.is_dir():
                    parser.error(f"Input path is a directory, not a file: {args.input!r}")
                input_file = stack.enter_context(source.open(newline="", encoding="utf-8-sig"))
            except FileNotFoundError:
                parser.error(f"Input file not found: {args.input!r}")
            except PermissionError:
                parser.error(f"Permission denied reading input file: {args.input!r}")
            except (OSError, ValueError) as exc:
                parser.error(f"Cannot read input file {args.input!r}: {exc}")
            if query_mode:
                values = read_queries(input_file, parser, args.skip_header)
            else:
                values = read_bids(input_file, parser, args.skip_header)
        else:
            if args.confirm:
                parser.error("-c cannot be used with piped input")
            if sys.stdin.isatty():
                if query_mode:
                    parser.error("Provide queries after -q, use -i file, or pipe input to stdin.")
                parser.error("Provide -b BID, -i file, or pipe input to stdin.")
            if query_mode:
                values = read_queries(sys.stdin, parser, args.skip_header)
            else:
                values = read_bids(sys.stdin, parser, args.skip_header)

        s = stack.enter_context(create_resilient_session())
        s.headers.update(HTTP_HEADERS)
        if query_mode:
            for query in values:
                process_query(s, query, count, args.confirm)
        else:
            for bid in values:
                resource_id = get_resource_id_for_bid(s, bid)
                if not resource_id:
                    print(f"No resource id found for bid {bid}", file=sys.stderr)
                    continue
                print(f"Resource id for bid {bid}: {resource_id}", file=sys.stderr)
                print_url(resource_id)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
