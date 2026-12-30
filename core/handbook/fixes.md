# Fixes for common computer problems

## No internet although Wi-Fi is connected | network dns wifi connected no internet website not loading
Check another device first; if that has no internet either, restart the router: 30 seconds without power. If only this computer is affected: switch Wi-Fi off and on, switch a VPN or proxy off, and check that date and time are right. If addresses open but names do not, it is the DNS: set 1.1.1.1 or 8.8.8.8 as DNS server. If a login page is needed (hotel, college), open http://neverssl.com.

## Reset the network on Windows | wifi dns flush winsock [windows]
In a terminal as administrator, one after another: ipconfig /flushdns, ipconfig /release, ipconfig /renew, netsh winsock reset, then restart. The last resort is Settings, Network and internet, Advanced network settings, Network reset; it forgets all Wi-Fi passwords.

## Reset the network on Linux | wifi dns networkmanager [linux]
nmcli device status shows the state. nmcli radio wifi off, then on, reconnects. sudo systemctl restart NetworkManager restarts the service. resolvectl flush-caches empties the DNS cache where systemd-resolved runs. ping 1.1.1.1 works but ping google.com does not: it is the DNS. rfkill list shows whether Wi-Fi is blocked, rfkill unblock wifi frees it.

## Reset the network on a Mac | wifi dns [mac]
Hold Option and click the Wi-Fi icon for details. Forget the network and join again in System Settings, Wi-Fi. DNS cache: sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder.

## Slow internet | speed lag ping download buffering
Test near the router or with a cable to see whether it is the Wi-Fi. Use the 5 GHz network when close. Stop downloads, cloud sync and updates. Restart the router. If a cable is slow too, it is the provider.

## Slow computer | lag freeze performance hang memory ram
See what uses the processor and memory: Task Manager (Ctrl+Shift+Esc), Activity Monitor on a Mac, System Monitor or htop on Linux. Close browser tabs and programs that are not needed, restart, take programs out of the autostart, keep at least 10 to 15 percent of the disk free, install updates, and check for heat and dust. A hard disk instead of an SSD, or 4 GB of memory, is a limit that settings cannot fix.

## Too many programs at start | startup autostart boot slow
Windows: Task Manager, Startup apps, disable what is not needed. Mac: System Settings, General, Login Items. KDE: System Settings, Autostart; GNOME: Tweaks, Startup Applications. systemd-analyze blame shows what makes Linux start slowly.

## No sound | audio speaker headphones muted silent
Check that nothing is muted, in the system and in the program, and that the right output is chosen: HDMI screens and Bluetooth headsets often take it over. Unplug and replug the headphones. Then restart the sound service or the computer.

## Restart the sound on Windows | audio service [windows]
Right-click the speaker icon, Sound settings, choose the output, then Troubleshoot. In a terminal as administrator: net stop audiosrv, then net start audiosrv. If the device is missing: Device Manager, Sound, uninstall the device and restart.

## Restart the sound on Linux | pipewire pulseaudio wireplumber audio [linux]
systemctl --user restart pipewire pipewire-pulse wireplumber. wpctl status shows the devices, wpctl set-default with a number chooses one, wpctl set-mute @DEFAULT_AUDIO_SINK@ 0 unmutes. pavucontrol shows which program plays where.

## Microphone does not work | mic recording voice input call
Check the mute key of the headset and laptop, the chosen input in the sound settings, and that the program may use the microphone: Windows Settings, Privacy and security, Microphone; Mac System Settings, Privacy and Security. In a browser click the lock beside the address. Bluetooth headsets sound worse while their microphone is in use; that is normal.

## Bluetooth does not connect | headset earbuds pair pairing
Switch Bluetooth off and on, charge the device, bring it close, and disconnect it from the phone. Remove it from the list and pair again: hold its button until the light blinks. On Linux: sudo systemctl restart bluetooth; bluetoothctl can remove and pair devices.

## Disk is full | storage space clean delete free up
Empty the trash and the downloads folder, look for the largest files, and uninstall unused games. Windows: Settings, System, Storage, Cleanup recommendations. Mac: System Settings, General, Storage. Linux: the package cache (sudo pacman -Sc, sudo apt clean, sudo dnf clean all), old logs (sudo journalctl --vacuum-size=200M), unused Flatpaks (flatpak uninstall --unused).

## A program is frozen or will not start | crash not responding hang close force
Windows: Ctrl+Shift+Esc, choose it, End task. Mac: Cmd+Option+Esc. Linux: close it, or pkill with its name; on KDE Ctrl+Alt+Esc and a click ends a window. If it will not start: restart the computer, update the program, start it from a terminal to see the error, and only then reinstall it.

## Blue screen on Windows | bsod crash restart stop code [windows]
Note the stop code and search for it. Undo what changed last: a driver, an update, new memory. In a terminal as administrator: DISM /Online /Cleanup-Image /RestoreHealth, then sfc /scannow. Test the memory with Windows Memory Diagnostic. If it does not start: after three failed starts the repair menu appears, with safe mode and system restore.

## Windows Update fails | error 0x8007 stuck updates [windows]
Have 20 GB free, restart, and try again. Settings, System, Troubleshoot, Other troubleshooters, Windows Update. Then DISM and sfc as for a blue screen. As the last step stop the services wuauserv and bits, rename C:\Windows\SoftwareDistribution, and start them again.

## Package manager problems on Arch | pacman yay lock keyring update aur [linux]
Always update everything together: sudo pacman -Syu. "Unable to lock database": make sure no pacman runs, then remove /var/lib/pacman/db.lck. Signature errors: sudo pacman -Sy archlinux-keyring, then sudo pacman -Su. Look at archlinux.org for news before large updates. EndeavourOS has its own endeavouros-keyring too.

## Package manager problems on Debian and Ubuntu | apt dpkg lock broken [linux]
"Could not get lock": wait for the automatic update to finish. Broken packages: sudo dpkg --configure -a, then sudo apt --fix-broken install, then sudo apt update and sudo apt upgrade.

## NVIDIA on Linux | graphics driver black screen gpu wayland [linux]
nvidia-smi shows whether the driver runs. After a kernel update restart first. Arch: nvidia or nvidia-open with the matching kernel, or nvidia-open-dkms with headers. On laptops prime-run starts a program on the NVIDIA card. Secure Boot blocks unsigned drivers. For Wayland the kernel option nvidia_drm.modeset=1 is needed, which newer drivers set themselves.

## Computer is hot or loud | fan temperature overheating thermal throttle
Put it on a hard, flat surface and clear the vents of dust. See which program uses the processor. Limit the frame rate in games, use the balanced power mode, and switch turbo boost off if needed. Above about 95 degrees the processor slows down to protect itself; if it often gets there at rest, the cooler needs cleaning or new paste.

## Battery drains fast | laptop power charge
Lower the brightness, use the power saver, close the browser tabs that play or load, and see which program uses most. Windows: powercfg /batteryreport writes a report about its health. Mac: System Settings, Battery. Linux: upower -i $(upower -e | grep BAT) shows the capacity left. Charging to 80 percent makes a battery last longer.

## Low frame rate in games | fps stutter lag gaming
Update the graphics driver, plug the laptop in, use the performance mode, and make sure the game uses the dedicated graphics card. Lower shadows, resolution and ray tracing first, and use DLSS, FSR or XeSS. Close the browser and recorders. Stutter with a full graphics memory: lower the textures. On Linux try another Proton version; gamemoderun %command% in the start options can help.

## Second screen is not found | monitor display hdmi external
Check the cable and the input chosen on the screen, try another port, then restart with it connected. Windows: Win+P, Extend. Not every USB-C port carries a picture. Wrong resolution or 30 Hz usually means the cable or adapter is too old.

## Printer does not print | print queue offline
Switch it off and on, check paper and ink, and that computer and printer are in the same network. Delete stuck jobs. Windows: restart the service Print Spooler. Linux: localhost:631 shows CUPS. If it stays offline, remove the printer and add it again.

## USB stick or drive is not found | external disk mount not recognized
Try another port and cable, without a hub. Windows: Disk Management shows it even without a letter; give it one. Linux: lsblk lists it. Do not format it if the files matter: copy or rescue them first.

## Deleted a file | recover restore lost trash
Look in the trash and in the trash of cloud services. Windows: right-click the folder, Restore previous versions. Mac: Time Machine. If it is gone, use the drive as little as possible and run a recovery program such as PhotoRec from another drive. "Undo" in Hexvert brings back what Hexvert moved or deleted.

## Forgotten Wi-Fi password | show saved wifi password
On this computer, if it was connected: Windows Settings, Network and internet, Wi-Fi, Manage known networks, or netsh wlan show profile name="NAME" key=clear. Linux: nmcli device wifi show-password. Mac: System Settings, Wi-Fi, the three dots beside the network. The router's own label often has it too.

## Browser is slow or pages look broken | cache cookies extension website error
Reload without the cache with Ctrl+Shift+R, try a private window, switch extensions off one by one, clear the data of that one site, and update the browser. If a site fails in every browser, it is the site or the network.

## Virus or strange pop-ups | malware scam security hacked
Do not call numbers in pop-ups and do not let strangers onto the computer. Close the browser, remove unknown extensions and take away permission for notifications. Windows: Windows Security, Virus and threat protection, Full scan, then the offline scan. Change passwords from another device and use two-step login.

## Python and pip errors | python module not found pip venv externally managed
ModuleNotFoundError: the package is missing in this Python; python -m pip install NAME uses the right one. "externally-managed-environment" on Linux: python -m venv .venv, then source .venv/bin/activate, then install. Windows: .venv\Scripts\activate. The name to install can differ: cv2 is opencv-python, PIL is pillow, sklearn is scikit-learn, bs4 is beautifulsoup4, yaml is PyYAML.

## Git problems | git push rejected merge conflict undo commit
Push rejected: git pull, solve conflicts, push again. Undo the last commit but keep the changes: git reset --soft HEAD~1. Take a file back to the last commit: git restore FILE; this loses its changes. Conflict: edit between the markers, git add, git commit. git status always says what to do next. git reflog finds commits that seem lost.

## Permission denied | access administrator sudo rights
Linux and Mac: ls -l shows the owner; chmod +x makes a script runnable; own files belong in the home folder, so do not solve it with sudo there. Windows: open the program with Run as administrator, or take the file out of a protected folder.

## Clock is wrong | time date timezone dual boot
Switch automatic time on: Windows Settings, Time and language; Linux: sudo timedatectl set-ntp true. If it is wrong by hours after using Windows and Linux on one computer: timedatectl set-local-rtc 1 makes Linux read the clock as Windows does. If it is always reset, the battery on the mainboard is empty.
