# The assistant's animations — credits and licence

The files in this folder (`*.mp4`, `avatar.png`) show the community "大肥鱼" whale maid (called **Flower** in InfraFlow AI), and come from
**dsh-pet** by PC2005-cloud — <https://github.com/PC2005-cloud/dsh-pet>.

* Character prototype 溟月 by [@上善无形](https://space.bilibili.com/4456176); DeepSeek maid-whale version by
  [@ZipZipPipe](https://space.bilibili.com/4168597). A community fan character, **not an official DeepSeek image**.
* Licence: **CC BY-NC-SA 4.0** (attribution · non-commercial · share-alike) —
  <https://creativecommons.org/licenses/by-nc-sa/4.0/>. These files may not be used commercially; if InfraFlow AI is ever
  sold, replace them.
* Changes made here: 45 of the 115 animations selected; each cropped to 448×352, scaled to 336×264 and re-encoded as
  H.264 with the transparency stored below the picture ("stacked alpha"); `avatar.png` cut from the first idle frame.
  Made with `web/tools/pet_assets.py`; served at /pet by the app. The adapted files are shared under the same licence.

The code that plays them (web/src/pet) is part of InfraFlow AI; its behaviour follows dsh-pet and the DeepSeek Balance
Whale Widget (<https://github.com/MeteorNOX/DeepSeek-Balance-Whale-Widget>, MIT code). No image, sound or animation from
the whale widget is used — its art is not licensed for reuse.
