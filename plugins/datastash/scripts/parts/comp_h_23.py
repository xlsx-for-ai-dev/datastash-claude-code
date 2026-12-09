def _stdin_text():
    text = sys.stdin.read()
    if not text.strip():
        die("send the message text on stdin")
    return text.rstrip("\n")


def cmd_reply(args):
    """The person answers one message (any inbox of the agent workbook); it lands in its sender's inbox from "person"."""
    args = [a for a in args if a != "-"]
    if len(args) != 1 or not re.fullmatch(r"\d{1,16}", args[0]):
        die("usage: datastash reply MESSAGE_ID -   (the text on stdin)")
    return _person_post({"reply_to": int(args[0]), "message": _stdin_text()})


def cmd_send(args):
    """The person sends a message to an agent's inbox, from "person"."""
    subject = None
    if "--subject" in args:
        i = args.index("--subject")
        subject = args[i + 1] if i + 1 < len(args) else die("--subject needs text")
        args = args[:i] + args[i + 2:]
    args = [a for a in args if a != "-"]
    if len(args) != 1 or not args[0].strip():
        die("usage: datastash send AGENT [--subject TEXT] -   (the text on stdin)")
    body = {"to": args[0].strip(), "message": _stdin_text()}
    if subject:
        body["subject"] = subject
    return _person_post(body)
