#!/bin/sh
# Install the frieren RAM-deploy manager onto an OpenWrt router.
#
# Usage: ./install.sh [router] [ssh_user]
#   router   default 192.168.1.1
#   ssh_user default root
#
# You will be prompted for the SSH password. After install, run:
#   ssh root@<router> frieren start
set -e
ROUTER=${1:-192.168.1.1}
SSH_USER=${2:-root}
DIR=$(cd "$(dirname "$0")" && pwd)

echo "Installing ram-deploy manager to $SSH_USER@$ROUTER:/usr/bin/frieren ..."
scp -O "$DIR/frieren" "$SSH_USER@$ROUTER:/tmp/frieren-ram-install"
ssh "$SSH_USER@$ROUTER" 'mv /tmp/frieren-ram-install /usr/bin/frieren && chmod +x /usr/bin/frieren && sh -n /usr/bin/frieren && echo OK'
echo
echo "Installed. Now run:  ssh $SSH_USER@$ROUTER 'frieren start'"