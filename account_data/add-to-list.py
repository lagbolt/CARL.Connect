#
#  Add items to a list.
#
#  Usage: python add_to_list.py -d <destination list name> [-i <input_file>] [-b] [-x] [item1 item2 ...]
#
#  You can specify items on the command line, or in an input file, or both.
#  If you specify both, the items from the command line will be added first.
#  Items are taken from the input file one per line.
#  The items can be specified by resource ID or by bid. Use the -b flag to indicate that the items are bids.
#  
#  Prompts interactively for your library account credentials.
#
#  Version: 0.1.0  12/3/2026
#
#  License:
#  CC BY-NC-SA 4.0, https://creativecommons.org/licenses/by-nc-sa/4.0/
#  Graeme Williams
#  carryonwilliams@gmail.com
#

import argparse

from fcpl_shared.common import HTTP_HEADERS, create_resilient_session
from fcpl_shared.search import search_request ;
from fcpl_shared.account import (
    ListItem,
    ListInfo,
    add_list_item,
    create_and_add,
    get_list_of_lists,
)
from fcpl_shared.cli import interactive_login, run_cli


def find_list_by_name(lists, name):
    for list_info in lists:
        if list_info.list_name == name:
            return list_info
    return None


def get_resource_id_from_bid(s, bid: str) -> str|None:
    search_term = f"bid:{bid}"
    search_result = search_request(s, search_term)
    if ("trustedRecords" not in search_result) or (not search_result["trustedRecords"]):
        return None
    first_record = search_result["trustedRecords"][0]
    if first_record["preferredBidDbId"]:          # preferredBidDbId is always present, but can be empty
        return first_record["preferredBidDbId"]
    else:
        # This branch happens when the result has multiple formats or editions.
        #  I'm not sure if this can happen with a bid search.
        iid = first_record["id"]
        iid_query = f"iid: {iid}"
        iid_result = search_request(s, iid_query, frbr_search=False)
        resource = iid_result["resources"][0]
        return resource["id"]


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument('items', nargs='*', help='Items to be added to the list (optional)')
    parser.add_argument("-d", "--destination", required=True, help="Destination list name or number (required)")
    parser.add_argument('-i', '--input', type=str, help='Input file name (optional)')
    parser.add_argument('-b', '--bid', action='store_true', help='Input values are bids not resource IDs')
    parser.add_argument('-x', action='store_true', help='Do not mask password input')
    args = parser.parse_args()
    return args


def main():
    args = parse_args()

    with create_resilient_session() as session:
        session.headers.update(HTTP_HEADERS)
        interactive_login(session, show_password=args.x)

        name_or_code = args.destination
        if name_or_code.isdigit():
            destination_list = ListInfo("NoName", name_or_code, 0)
        else:
            lists = get_list_of_lists(session)
            destination_list = find_list_by_name(lists, args.destination)

        for item in args.items:
            if args.bid:
                resource_id = get_resource_id_from_bid(session, item)
            else:
                resource_id = item
            list_item = ListItem(resource_id)  # type: ignore

            if destination_list:
                add_list_item(session, destination_list, list_item)
            else:
                destination_list = create_and_add(session, args.destination, list_item)

        if args.input:
            with open(args.input, 'r') as f:
                for line in f:
                    item = line.strip()
                    if args.bid:
                        resource_id = get_resource_id_from_bid(session, item)
                    else:
                        resource_id = item
                    list_item = ListItem(resource_id)  # type: ignore

                    if destination_list:
                        add_list_item(session, destination_list, list_item)
                    else:
                        destination_list = create_and_add(session, args.destination, list_item)


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
