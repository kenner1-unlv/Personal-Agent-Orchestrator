# Private mesh transport checkpoint

The owner enrolled Windows, Android phone and AGX Orin in Tailscale interactively. No account
credentials, login URLs, auth keys, device addresses, peer keys or user/device identities were
copied to source/model output. Local deterministic CLI processing exposed only status booleans.

## Executed

- Windows and Orin reported online; matching tailnet identity and expected Orin peer verified.
- Ordinary OpenSSH reached the Orin through its tailnet address while checking the already
  trusted SSH host key. Tailscale did not replace the SSH authorization layer.
- Private client configuration now routes `pao-orin` and the existing worker SSH alias over
  Tailscale. Existing usernames, identities and worker binding were preserved. Original client
  configuration was backed up outside source; validation failure would restore it.
- `pao-orin-lan` was independently verified as the retained LAN fallback.
- The fixed worker protocol succeeded over the mesh with no queued action. Attempts to obtain
  an unrestricted shell or direct port forwarding were rejected by the existing forced-command
  key. Transfer policy stayed disabled; no corpus job was rerun.
- No tailnet grants, application permissions, public application listeners, router forwarding,
  model configuration or chat deployment changed. Phone enrollment is owner-reported; private
  phone-to-application functionality is not independently claimed.

## Usage and boundaries

```sh
ssh pao-orin
ssh pao-orin-lan
```

The first uses the private mesh; the second is the LAN fallback. Mesh connectivity is not tool
authorization. Existing application identity/policy gates and SSH key restrictions remain required.
The worker continues making outbound connections and has no general remote-shell capability.

Tailscale SSH is a separate feature that replaces the SSH server for tailnet traffic when enabled.
This setup deliberately retains ordinary OpenSSH and its key/forced-command behavior; see
[OpenSSH over Tailscale](https://tailscale.com/docs/reference/ssh-over-tailscale) and
[Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh).

Remaining: review the owner's complete existing tailnet policy and apply least-privilege device/
service grants without removing unrelated access. Do not claim segmentation merely because
devices joined: matching grants are additive, including any existing broad rules. Future vision
nodes should receive only their required service access, not mail/database access. See
[grants](https://tailscale.com/docs/features/access-control/grants/grants-explained).

The private dashboard/MCP interface is future work. Telegram remains a separate cloud transport;
Tailscale does not change bot-chat encryption or authorize private document disclosure there.
No dashboard, phone command channel, new worker permissions or embedding/generation pipeline was
introduced by this network checkpoint.
