"""DiscordChatChannel: unset keeps one channel; set splits commands and chat from notifications."""
import ast
import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

ROOT = Path(__file__).resolve().parent


def load(names, namespace):
    tree = ast.parse((ROOT / "bridgeipelago.py").read_text(encoding="utf-8"))
    nodes = [n for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]
    for node in nodes:
        node.decorator_list = []
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridgeipelago.py", "exec"), namespace)
    return namespace


def chat_channel_id(**discord_config):
    config = {"DiscordBroadcastChannel": "1", **discord_config}
    return load({"ChatChannelID"}, {"CoreConfig": {"DiscordConfig": config}})["ChatChannelID"]()


def relayed(*messages):
    """Run the chat queue and return (texts sent to chat, texts sent to notifications)."""
    queue = list(messages)
    chat, main = AsyncMock(), AsyncMock()
    ns = load({"ProcessChatQueue"}, {
        "chat_queue": SimpleNamespace(empty=lambda: not queue, get=lambda: queue.pop(0)),
        "CoreConfig": {"ArchipelagoConfig": {"ArchipelagoBotSlot": "Bot"},
                       "RelayConfig": {"SendOwnSlotMessages": False}},
        "SendChatChannelMessage": chat, "SendMainChannelMessage": main,
        "SendDebugChannelMessage": AsyncMock(), "WriteToErrorLog": lambda *_: None,
    })
    while queue:
        asyncio.run(ns["ProcessChatQueue"]())
    return [c.args[0] for c in chat.await_args_list], [c.args[0] for c in main.await_args_list]


def ap(kind, text):
    return {"type": "APMessage", "data": {"type": kind, "message": text, "data": [{"text": text}]}}


class ChatChannelTests(unittest.TestCase):
    def test_unset_or_empty_means_the_broadcast_channel(self):
        self.assertEqual(chat_channel_id(), "1")
        self.assertEqual(chat_channel_id(DiscordChatChannel=""), "1")
        self.assertEqual(chat_channel_id(DiscordChatChannel="2"), "2")

    def test_game_chat_goes_to_chat_and_events_to_notifications(self):
        chat, main = relayed(ap("Chat", "Alice: hi"), ap("ServerChat", "[Server]: hi"),
                             ap("Goal", "Alice reached the goal"), ap("Release", "Alice released"),
                             {"type": "CORE", "data": {"text": "room asleep"}, "flag": "None"})
        self.assertEqual(chat, ["Alice: hi", "[Server]: hi"])
        self.assertEqual(main, ["Alice reached the goal", "Alice released", "room asleep"])

    def test_commands_are_only_taken_from_the_chat_channel(self):
        send = AsyncMock()
        ns = load({"on_message"}, {
            "discord_client": SimpleNamespace(user=object()), "ChatChannel": SimpleNamespace(id=2),
            "PrefixCommandsEnabled": lambda: True, "Command_Hello": send,
            "CoreConfig": {"DrawbridgeConfig": {"DiscordBridgeEnabled": False}},
        })
        for channel_id, expected in ((1, 0), (2, 1)):
            message = SimpleNamespace(author="a", channel=SimpleNamespace(id=channel_id), content="$hello")
            asyncio.run(ns["on_message"](message))
            self.assertEqual(send.await_count, expected)

    def test_replies_never_ping(self):
        channel = SimpleNamespace(send=AsyncMock())
        ns = load({"SendChatChannelMessage"}, {"ChatChannel": channel, "discord": discord})
        asyncio.run(ns["SendChatChannelMessage"]("@everyone"))
        self.assertFalse(channel.send.await_args.kwargs["allowed_mentions"].everyone)


if __name__ == "__main__":
    unittest.main()
