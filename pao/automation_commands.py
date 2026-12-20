"""Trusted owner-command adapter. Never exposes settings, model tools or arbitrary actions."""

from pao.automation_wire import load_automation


class FilebotCommands:
    def __init__(self, settings_file):
        self.settings_file = settings_file

    def request_check(self, update_id):
        if type(update_id) is not int or not 0 <= update_id < 2**63 - 1:
            raise ValueError("automation_update_invalid")
        queue, _, policy, _ = load_automation(self.settings_file)
        queue.request(policy, manual=True, request_id="telegram-" + str(update_id))
        return "Filebot check requested. Pending or running work is reused; the PC may still be offline."
