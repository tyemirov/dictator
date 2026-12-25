"""Higgs TTS 3 voice cloning in a separate model server process."""

MODEL_NAME = "higgs-tts-3"
SAMPLE_RATE_HZ = 24_000
# The languages in the model card of the pinned revision in catalog.json.
LANGUAGES = frozenset(
    "af ar as ast az ba be bg bn bs ca ceb ckb cs cy da de el en eo es et eu fa fi fr ga gl gu ha he hi hr ht hu hy "
    "id is it ja jv ka kab kam kea kk kn ko ky la lb lg ln lt luo lv mhr mi mk ml mn mr ms mt ne nl no nso ny oc om "
    "pa pl ps pt ro ru rw sd sk sl sn so sq sr sv sw ta te tg th tl tr ug uk umb ur uz vi xh zh zu".split()
)
