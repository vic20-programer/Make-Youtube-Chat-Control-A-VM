import pytchat
import subprocess
import time
import threading
import re
from collections import deque
from datetime import datetime, timedelta


class VMController:
    def __init__(self, vm_name, stream_id):
        self.vm_name = vm_name
        self.stream_id = stream_id

        # Set full path to VBoxManage
        import os
        if os.path.exists(r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"):
            self.vbox_path = r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"
        elif os.path.exists(r"C:\Program Files (x86)\Oracle\VirtualBox\VBoxManage.exe"):
            self.vbox_path = r"C:\Program Files (x86)\Oracle\VirtualBox\VBoxManage.exe"
        else:
            self.vbox_path = "VBoxManage"

        self.command_queue = deque()
        self.running = True
        self.chat = None  # Store chat object

        # Rate limiting
        self.cooldowns = {
            'startvm': timedelta(seconds=300),  # 5 minutes
            'restore': timedelta(seconds=60),  # 1 minute
        }
        self.last_command_time = {}

        # Key mappings for scancodes
        self.scancode_map = {
            'esc': '01', 'f1': '3b', 'f2': '3c', 'f3': '3d', 'f4': '3e',
            'f5': '3f', 'f6': '40', 'f7': '41', 'f8': '42', 'f9': '43',
            'f10': '44', 'f11': '57', 'f12': '58',
            'enter': '1c', 'tab': '0f', 'backspace': '0e', 'space': '39',
            'left': '4b', 'right': '4d', 'up': '48', 'down': '50',
            'home': '47', 'end': '4f', 'pageup': '49', 'pagedown': '51',
            'delete': '53', 'insert': '52',
        }

        # Modifier keys
        self.modifiers = {
            'ctrl': '1d',
            'shift': '2a',
            'alt': '38',
            'win': 'e05b'
        }

    def vboxmanage(self, *args):
        """Execute VBoxManage command"""
        try:
            cmd = [self.vbox_path] + list(args)
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            return result.returncode == 0, result.stdout, result.stderr
        except Exception as e:
            print(f"VBoxManage error: {e}")
            return False, "", str(e)

    def check_cooldown(self, command):
        """Check if command is on cooldown"""
        if command in self.cooldowns:
            if command in self.last_command_time:
                elapsed = datetime.now() - self.last_command_time[command]
                if elapsed < self.cooldowns[command]:
                    remaining = (self.cooldowns[command] - elapsed).total_seconds()
                    return False, remaining
            self.last_command_time[command] = datetime.now()
        return True, 0

    def inject_keyboard_string(self, text):
        """Inject text using VBoxManage keyboardputstring"""
        success, _, _ = self.vboxmanage('controlvm', self.vm_name, 'keyboardputstring', text)
        return success

    def inject_scancode(self, scancode, press=True, release=True):
        """Inject keyboard scancode"""
        success = True

        if press:
            result, _, _ = self.vboxmanage('controlvm', self.vm_name, 'keyboardputscancode', scancode)
            success = success and result
            if release:
                time.sleep(0.02)  # Small delay between press and release

        if release:
            release_code = format(int(scancode, 16) + 0x80, '02x')
            result, _, _ = self.vboxmanage('controlvm', self.vm_name, 'keyboardputscancode', release_code)
            success = success and result

        return success

    def inject_key_combo(self, keys):
        """Inject key combination (e.g., ctrl+v)"""
        key_list = [k.strip().lower() for k in keys.split('+')]

        # Press modifiers
        for key in key_list[:-1]:
            if key in self.modifiers:
                self.inject_scancode(self.modifiers[key], press=True, release=False)
                time.sleep(0.05)

        # Press and release main key
        main_key = key_list[-1]
        if main_key in self.scancode_map:
            self.inject_scancode(self.scancode_map[main_key])
        elif len(main_key) == 1:
            self.inject_keyboard_string(main_key)

        time.sleep(0.05)

        # Release modifiers in reverse
        for key in reversed(key_list[:-1]):
            if key in self.modifiers:
                release_code = format(int(self.modifiers[key], 16) + 0x80, '02x')
                self.inject_scancode(release_code, press=False, release=False)

    def move_mouse(self, x, y, absolute=False):
        """Move mouse cursor"""
        if absolute:
            self.vboxmanage('controlvm', self.vm_name, 'setmouseabs', str(x), str(y))
        else:
            self.vboxmanage('controlvm', self.vm_name, 'mousemoverel', str(x), str(y))

    def click_mouse(self, button=1, count=1):
        """Click mouse button"""
        for _ in range(count):
            self.vboxmanage('controlvm', self.vm_name, 'mousebutton', str(button), '1')
            time.sleep(0.05)
            self.vboxmanage('controlvm', self.vm_name, 'mousebutton', str(button), '0')
            time.sleep(0.1)

    def process_command(self, username, command_text):
        """Process individual command"""
        parts = command_text.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        args = parts[1] if len(parts) > 1 else ""

        print(f"[{username}] {command_text}")

        # Start VM commands
        if cmd in ['!startvm', '!modlaunch', '!launchvm', '!start_mc', '!startmc', '!restore']:
            can_run, remaining = self.check_cooldown('startvm')
            if not can_run:
                print(f"  -> On cooldown ({remaining:.0f}s remaining)")
                return

            print("  -> Starting/restoring VM...")
            self.vboxmanage('snapshot', self.vm_name, 'restore', 'clean_snapshot')
            time.sleep(1)
            self.vboxmanage('startvm', self.vm_name, '--type', 'gui')
            return

        # Move mouse (relative)
        if cmd == '!move':
            try:
                args_list = args.split()
                if args_list[0] in ['left', 'right', 'up', 'down']:
                    direction = args_list[0]
                    amount = int(args_list[1]) if len(args_list) > 1 else 10
                    dx, dy = 0, 0
                    if direction == 'left':
                        dx = -amount
                    elif direction == 'right':
                        dx = amount
                    elif direction == 'up':
                        dy = -amount
                    elif direction == 'down':
                        dy = amount
                else:
                    dx, dy = int(args_list[0]), int(args_list[1])

                self.move_mouse(dx, dy, absolute=False)
                print(f"  -> Moved mouse ({dx}, {dy})")
            except:
                print("  -> Invalid move syntax")
            return

        # Move mouse (absolute)
        if cmd == '!abs':
            try:
                x, y = map(int, args.split())
                self.move_mouse(x, y, absolute=True)
                print(f"  -> Moved mouse to ({x}, {y})")
            except:
                print("  -> Invalid abs syntax")
            return

        # Click
        if cmd == '!click':
            count = int(args) if args else 1
            self.click_mouse(1, count)
            print(f"  -> Clicked {count} time(s)")
            return

        if cmd == '!rclick':
            self.click_mouse(2, 1)
            print("  -> Right clicked")
            return

        if cmd == '!mclick':
            self.click_mouse(3, 1)
            print("  -> Middle clicked")
            return

        # Type text
        if cmd == '!type':
            self.inject_keyboard_string(args)
            print(f"  -> Typed: {args}")
            return

        # Type and press Enter
        if cmd == '!send':
            # Add newline to the text instead of sending Enter scancode
            self.inject_keyboard_string(args + '\n')
            print(f"  -> Sent: {args}")
            return

        # Press key
        if cmd == '!key':
            try:
                key_parts = args.split()
                key = key_parts[0].lower()

                if key in self.scancode_map:
                    # Send press and release together
                    release_code = format(int(self.scancode_map[key], 16) + 0x80, '02x')
                    self.vboxmanage('controlvm', self.vm_name, 'keyboardputscancode',
                                    self.scancode_map[key], release_code)
                elif len(key) == 1:
                    self.inject_keyboard_string(key)

                print(f"  -> Pressed {key}")
            except:
                print("  -> Invalid key syntax")
            return

        # Key combo
        if cmd == '!combo':
            self.inject_key_combo(args)
            print(f"  -> Combo: {args}")
            return

        # Keydown/Keyup
        if cmd == '!keydown':
            key = args.lower()
            if key in self.modifiers:
                self.inject_scancode(self.modifiers[key], press=True, release=False)
            elif key in self.scancode_map:
                self.inject_scancode(self.scancode_map[key], press=True, release=False)
            print(f"  -> Key down: {key}")
            return

        if cmd == '!keyup':
            key = args.lower()
            if key in self.modifiers:
                release_code = format(int(self.modifiers[key], 16) + 0x80, '02x')
                self.inject_scancode(release_code, press=False, release=False)
            elif key in self.scancode_map:
                release_code = format(int(self.scancode_map[key], 16) + 0x80, '02x')
                self.inject_scancode(release_code, press=False, release=False)
            print(f"  -> Key up: {key}")
            return

        # Wait
        if cmd == '!wait':
            try:
                duration = float(args)
                time.sleep(duration)
                print(f"  -> Waited {duration}s")
            except:
                print("  -> Invalid wait syntax")
            return

        # Scroll
        if cmd == '!scroll':
            try:
                delta = int(args)
                print(f"  -> Scroll {delta} (requires implementation)")
            except:
                print("  -> Invalid scroll syntax")
            return

    def read_chat_messages(self):
        """Read messages from chat in main thread"""
        while self.chat.is_alive() and self.running:
            try:
                for c in self.chat.get().sync_items():
                    message = c.message.strip()

                    # Only process commands starting with !
                    if message.startswith('!'):
                        self.command_queue.append((c.author.name, message))
            except Exception as e:
                print(f"Chat error: {e}")
                time.sleep(1)

    def command_processor(self):
        """Process commands from queue"""
        while self.running:
            if self.command_queue:
                username, command = self.command_queue.popleft()
                try:
                    self.process_command(username, command)
                except Exception as e:
                    print(f"Error processing command: {e}")

                time.sleep(0.1)
            else:
                time.sleep(0.05)

    def run(self):
        """Start the controller"""
        print("Starting VM Controller...")
        print(f"VM Name: {self.vm_name}")
        print(f"Stream ID: {self.stream_id}")
        print("-" * 50)

        # Create chat object in main thread
        print(f"Connecting to stream: {self.stream_id}")
        self.chat = pytchat.create(video_id=self.stream_id)

        # Start only the command processor thread
        processor_thread = threading.Thread(target=self.command_processor, daemon=True)
        processor_thread.start()

        # Read chat in main thread (fixes signal issue)
        try:
            self.read_chat_messages()
        except KeyboardInterrupt:
            print("\nStopping controller...")
            self.running = False
            if self.chat:
                self.chat.terminate()


if __name__ == "__main__":
    # Configuration
    VM_NAME = input("VM name: ")  # Change to your VM name
    STREAM_ID = input("Stream id the string after v= in the url: ")  # Change to your YouTube video ID

    controller = VMController(VM_NAME, STREAM_ID)
    controller.run()