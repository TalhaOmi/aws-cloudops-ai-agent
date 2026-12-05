---
id: rb-disk-full
title: Disk full on EC2 or container host
tags: [ec2, ebs, disk, volume, enospc, filesystem, space, inode, logs]
---
# Disk full on EC2 or container host

Symptoms: 'No space left on device', failed writes, services crashing on log or temp files.

## Steps
1. Confirm: `df -h` and `df -i` to separate block exhaustion from inode exhaustion.
2. Find the culprit: `du -xh / --max-depth=2 | sort -h | tail`; usual suspects are /var/log, docker overlay, tmp.
3. Mitigate: compress or move old logs and run log rotation; prune unused container images.
4. Capacity: grow the EBS volume (modify-volume) then `growpart` and `resize2fs`/`xfs_growfs`.
5. Prevent: CloudWatch agent disk alarm at 80 percent, logrotate policy, ship logs off-box.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
