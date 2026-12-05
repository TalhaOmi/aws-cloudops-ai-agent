---
id: rb-cert-expired
title: Expired TLS certificate
tags: [tls, ssl, certificate, x509, acm, handshake, expired, renewal, https]
---
# Expired TLS certificate

Symptoms: handshake failures, 'certificate has expired', clients refusing to connect, sudden total outage on one hostname.

## Steps
1. Confirm: `openssl s_client -connect host:443 -servername host | openssl x509 -noout -dates`.
2. Mitigate: import or re-issue the certificate in ACM and attach it to the load balancer or CloudFront.
3. If ACM renewal is stuck: check DNS validation CNAME records still exist.
4. Verify: re-run the openssl check from outside the VPC and watch handshake errors drop.
5. Prevent: ACM DaysToExpiry alarm at 30 days, owner on-call for validation records.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
