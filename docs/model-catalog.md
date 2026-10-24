# Model catalog

The platforms and models that projects can choose live in the database, in the `platforms` and `models` tables. The code reads them as a `Catalog` (`server/catalog.py`).

Catalog changes ship as **Alembic data migrations**. They're versioned in git, reviewed like code, and applied everywhere with `alembic upgrade head`, the same way as schema changes. The first one, `seed_initial_model_catalog`, is a working example.

A model can only run if a client is registered for its platform and type (`BaseClient` subclasses in `server/clients/`). `Pipeline.models_without_clients()` lists catalog models that can't run yet.

## Making a change

From the `server` folder:

```
../.venv/bin/alembic revision -m "add veo 4"
```

Then fill in `upgrade()` and `downgrade()` in the new file under `server/db/migrations/versions/`, and apply it with `../.venv/bin/alembic upgrade head`.

Write rows as literal values with a table defined inside the migration, as the seed migration does. **Don't import app code** (such as `server.db.tables` or `server.constants`): a migration must keep doing exactly what it did when it was written, even after that code changes.

### Add a model
```python
models = sa.table("models", sa.column("platform"), sa.column("id"), sa.column("type"),
                  sa.column("max_reference_images"), sa.column("supports_first_frame"),
                  sa.column("clip_seconds", postgresql.ARRAY(sa.Integer)), sa.column("retired"), sa.column("notes"))

def upgrade():
    op.bulk_insert(models, [{
        "platform": "google", "id": "veo-4", "type": "video",
        "max_reference_images": 3, "supports_first_frame": True, "clip_seconds": [4, 6, 8],
        "retired": False, "notes": "Verified against https://... on 2026-11-01",
    }])

def downgrade():
    op.execute(models.delete().where(models.c.platform == "google", models.c.id == "veo-4"))
```
A new platform also needs a row in `platforms`, inserted first.

### Fix a model's capabilities
```python
def upgrade():
    op.execute(models.update()
               .where(models.c.platform == "google", models.c.id == "veo-3.1-generate-preview")
               .values(clip_seconds=[4, 6, 8], notes="Verified against https://... on 2026-11-01"))
```
In `downgrade()`, set the previous values back.

### Retire a model
Set `retired` to true; don't delete the row. Retired models are no longer offered, but projects that already use them keep working until they choose another model. The database refuses to delete a model that a project still uses.

### Change the default model
New projects use the model marked `is_default` for each type (one per type, never a retired one). To switch, clear the old default and set the new one in the same migration, in that order. On a real deployment, this is how projects stop starting on Mock.

### Set a platform's default voice
`platforms.default_voice` is used for any speaker without a voice set on that platform. Leave it empty (as for every real platform today) to require a voice per character and for the narrator; the voice step then stops with "Set a voice for … on …" before calling the provider.

### Add a model type
A type is more than data: it needs code (a `ModelType` value in `server/constants/ai_platforms.py`, its input and output in `server/clients/payloads.py`, and the steps and clients that use it). Add the code and a migration inserting the type's name into `model_types` in the same change. A test fails if the two don't match, and the database rejects models whose type isn't in `model_types`.

## Capabilities

| Column | Meaning |
|---|---|
| `type` | `text`, `image`, `video`, `speech`, `music`, `lipsync` or `sound` (sound effects and ambience) |
| `max_reference_images` | How many reference images the model accepts (0 if none) |
| `supports_first_frame` | Whether a video model can start from a given image |
| `clip_seconds` | Clip lengths a video model can generate, shortest first |
| `aspect_ratios` | Shapes an image or video model can produce, such as `16:9`; image and video steps check the project's ratio against it before calling the provider |
| `max_seconds` | Longest clip a sound or music model can make; a sound effect, or music for a scene, longer than this fails before the provider is called, and ambience is made at most this long and looped. Generating a project's track in the new project form can't ask for more either |
| `supports_audio_reference` | Whether a music model can be given a track to make a variation on (`MusicInput.reference_audio`), for music a script asks for as a variation on a project track; without it, the variation is made from the track's description only |
| `supports_seed` | Whether the model takes a seed, which makes a result repeatable: runs give it the output's, entry's or project's seed (see Seeds in `docs/api.md`) or a new one, recorded on the take; its client's `generate()` must pass `seed` on |
| `supports_voice_cloning` | Whether a speech model can make a new voice from a recording of a speaker; its client must also implement `VoiceCloning` (`server/clients/speech_client.py`) |
| `is_default` | The model new projects use for its type |
| `notes` | Where and when the values were verified |

Leave capabilities at their "not supported" defaults until they're checked against the provider's documentation, and record the source in `notes`.
