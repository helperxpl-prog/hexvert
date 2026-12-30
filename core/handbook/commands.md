# Terminal commands

## Files and folders on Linux and Mac | terminal bash command list copy move find [linux] [mac]
pwd where am I. ls -la list. cd FOLDER. mkdir -p FOLDER. cp -r FROM TO. mv FROM TO. find . -iname "*word*" finds by name. grep -rn "text" . finds in files. du -sh * sizes, df -h free space. tar -xf FILE unpacks, unzip FILE too. less FILE reads. tail -f FILE follows a log. chmod +x FILE makes it runnable.

## Files and folders on Windows | powershell cmd terminal command [windows]
Get-Location or cd where am I. dir list. mkdir FOLDER. Copy-Item FROM TO -Recurse. Move-Item FROM TO. Get-ChildItem -Recurse -Filter *word* finds by name. Select-String -Path *.txt -Pattern "text" finds in files. Expand-Archive FILE.zip unpacks. Get-Content FILE -Wait follows a log.

## Install programs | winget pacman apt dnf brew flatpak package
Windows: winget search NAME, winget install ID, winget upgrade --all. Arch and EndeavourOS: sudo pacman -S NAME, yay -S NAME for the AUR, pacman -Ss WORD searches, sudo pacman -Rns NAME removes. Debian and Ubuntu: sudo apt install NAME, apt search WORD, sudo apt remove NAME. Fedora: sudo dnf install NAME. Mac with Homebrew: brew install NAME. Everywhere on Linux: flatpak install flathub ID.

## Services and logs on Linux | systemctl journalctl systemd [linux]
systemctl status NAME. sudo systemctl start, stop, restart, enable --now NAME; for services of the user add --user and leave sudo out. systemctl --failed lists broken ones. journalctl -u NAME -e the log of one, journalctl -b -p err errors since the start, journalctl -b -1 the start before.

## Information about the computer | system info hardware version specs
Windows: winver, systeminfo, dxdiag. Linux: uname -a, cat /etc/os-release, lscpu, free -h, lsblk, lspci -k, sensors. Mac: About This Mac, or sw_vers and system_profiler SPHardwareDataType.

## Processes and ports | kill task process port in use
Linux and Mac: ps aux | grep NAME, kill PID, pkill NAME; the port: ss -ltnp on Linux, lsof -i :8000 on a Mac. Windows: Get-Process NAME, Stop-Process -Name NAME, netstat -ano | findstr :8000, taskkill /PID NUMBER.

## Convert sound, pictures and video | ffmpeg imagemagick mp3 mp4
ffmpeg -i IN.mp4 OUT.mp3 takes the sound. ffmpeg -ss 00:01:00 -to 00:02:00 -i IN.mp4 -c copy OUT.mp4 cuts. ffmpeg -i IN.mov -vf scale=1280:-2 OUT.mp4 makes it smaller. magick IN.png OUT.jpg changes a picture. Hexvert's file_processor does most of this without a command.

## Git commands | git clone commit branch push
git clone ADDRESS. git status. git add -A, git commit -m "text", git push. git pull. git switch -c NAME new branch, git switch NAME change. git log --oneline. git diff. git stash puts changes aside, git stash pop brings them back.

## SSH and copying between computers | ssh scp key server remote
ssh-keygen -t ed25519 makes a key, ssh-copy-id USER@HOST puts it on the server. ssh USER@HOST connects. scp FILE USER@HOST:FOLDER copies, rsync -avP FROM/ USER@HOST:TO/ copies only what changed. The private key never leaves the computer.
