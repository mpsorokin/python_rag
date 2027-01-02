# Orbita Authentication Service

## Overview

The authentication service issues credentials for every Orbita product. It is owned by the Identity team and runs in three regions. Other services never see user passwords and only verify signed tokens.

## Access tokens

Access tokens are JWTs signed with EdDSA. An access token is valid for 15 minutes. Services verify the signature locally and must reject tokens whose audience does not match their own name. Access tokens cannot be extended, only replaced.

## Refresh tokens

A refresh token is valid for 30 days and can be used exactly once. Each refresh returns a new pair of tokens. If an old refresh token is presented again, the service revokes the entire session and writes a security event.

## Service accounts

Machine clients use the client credentials flow. Tokens issued to service accounts live for 60 minutes and carry no refresh token. Every service account has an owner team, and accounts without an owner are disabled at the end of the quarter.

## Signing key rotation

Signing keys rotate every 90 days. The new public key is published in the JWKS document 24 hours before it is used for signing, so that verifiers can refresh their caches. Retired keys stay in the document for two more days.

## Password rules

Passwords contain at least 12 characters and are hashed with Argon2id. The service checks new passwords against a list of leaked credentials. There is no forced periodic change.

## Lockout

After 10 failed attempts within 5 minutes the account is locked for 20 minutes. Support cannot unlock an account earlier, but the user can complete a password reset to regain access immediately.
