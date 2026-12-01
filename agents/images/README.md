# Images (`images`)

This agent makes pictures from descriptions, changes pictures by description, and resizes and converts them.
**There is no model in it.** The chat's model writes the prompt; the agent sends it to an image service and hands
back what the service made, or says exactly why it could not.

## Functions

| Function | Level | What it does | Works with |
|---|---|---|---|
| `image_status` | 0 | Which providers have a key, and what each function can do now. Reads no key, calls no provider | nothing |
| `image_connect` | 1 | Asks the person for one provider's key on the platform's form. Never in the chat | the form |
| `image_generate` | 1 | A picture from a prompt, handed to the chat as a file | a key, or none |
| `image_edit` | 1 | One to four of the chat's pictures changed as the prompt says | a key |
| `image_inspect` | 0 | A picture's format, pixels, bytes, transparency | itself |
| `image_convert` | 0 | A picture resized or in another format, without its metadata | itself |

## Providers

| Provider | Key | Default model | Makes | Changes | Notes |
|---|---|---|---|---|---|
| `google` | Gemini API key | `gemini-3.1-flash-image` (draft: `gemini-3.1-flash-lite-image`) | yes | yes | one picture to a request; no seed |
| `openai` | OpenAI API key | `gpt-image-2` | yes | yes | up to 4 in one request; transparent background; no seed |
| `flux` | Black Forest Labs key | `flux-2-pro` (draft: `flux-2-klein-9b`) | yes | yes | a job that is waited for; takes a seed |
| `free` | none | Pollinations `flux` (draft: `turbo`) | yes | no | one picture to a request; about one request in fifteen seconds |

With `provider: auto`, the providers whose key is kept are asked in the order above, and the free service when
no key is kept. A provider that fails for a reason of its own (its key, its credits, its being busy, a model it
does not have) is passed over for the next, and the result lists it under `tried`.

A model can be named in a call, with its provider, or kept beside the key (the `model` field of the credential),
so a newer model can be used without a new version of this agent.

### The free service

`free` is Pollinations' public picture address, which takes no key. It can be slow, it may mark a picture with
its logo, its allowance for an unknown caller is small, and it may change. It is here so the agent works the
moment it is installed. For regular use, add a key. Read that service's own terms before using its pictures
commercially.

## What is sent where

- A prompt goes to the one provider that makes the picture, and nowhere else.
- A picture to be changed is sent to the provider no larger than 2048 pixels on its longer side, re-encoded, with
  none of its metadata (no camera, place or author fields).
- A key travels in a header to its own provider only. FLUX hands back addresses to ask and to fetch from; the key
  is sent only to addresses under `bfl.ai`, and the picture's own address is fetched without it.
- `image_inspect` and `image_convert` send nothing anywhere.

## Refusals

- **A provider's content rules.** Each provider refuses some pictures. That comes back as `refused`, in the
  provider's words, and no other provider is put to the same request. The agent's instructions tell the model not
  to reword a request to get past a refusal.
- **Money.** Making a picture is billed by the providers that take a key. A request that went out and got no
  answer is not sent again: the result says whether it was made is unknown.
- **Not a picture.** An answer that is not a picture is never handed to the chat as one.

## Shapes, quality and size

| `shape` | Ratio | Pixels where the service takes them |
|---|---|---|
| `square` | 1:1 | 1024 x 1024 |
| `landscape` | 3:2 | 1248 x 832 (OpenAI 1536 x 1024) |
| `portrait` | 2:3 | 832 x 1248 (OpenAI 1024 x 1536) |
| `wide` | 16:9 | 1360 x 768 (OpenAI 1536 x 864 on models that take any size) |
| `tall` | 9:16 | 768 x 1360 (OpenAI 864 x 1536 on models that take any size) |

`quality` is `draft`, `standard` or `high`: OpenAI's `low`, `medium`, `high`; Google's lite model for a draft and
2K for high; FLUX's small model for a draft.

A chat file is at most 8 MiB less 64 KiB. A picture larger than that is handed over as JPEG, made smaller only
if it still does not fit, and the result's note says so.

## What it will not do

- Keep pictures. Each is a file of the chat it was made in.
- Write prompts, judge pictures, or describe one. It has no model.
- Change a picture without a provider key.
- Draw text layouts, charts or diagrams to measure. The `diagrams` agent does that.

## Verification status

Every function is covered by tests that start the agent's program and speak the standard's messages to it. The
four services are loopback stand-ins built from their published references (read 30 November 2026): they answer
with real pictures, refuse fields and values the references do not list, and refuse in each service's own error
shape. None of the four has yet been called live from this agent, and it has not yet been run on a DecentAI
deployment.
