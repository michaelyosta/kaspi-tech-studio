"""Trusted brand sets for scraper filtering and analyzer scoring."""

MICE_BRANDS = {
    "logitech", "razer", "zowie", "benq", "pulsar", "lamzu", "wlmouse", "endgame gear",
    "steelseries", "hyperx", "asus", "rog", "corsair", "glorious", "vgn", "vxe", "atk",
    "scyrox", "mchose", "zaopin", "ninjutso", "finalmouse", "waizowl", "darmoshark",
    "ajazz", "attack shark", "keychron", "rapoo", "delux", "redragon", "a4tech", "bloody",
    "apple", "microsoft", "ugreen", "xiaomi", "huawei", "msi", "gigabyte", "hp", "lenovo",
    "mad catz", "roccat", "turtle beach", "cooler master", "xtrfy", "cherry", "g-wolves",
}

KB_BRANDS = {
    "aula", "ajazz", "keychron", "nuphy", "akko", "monsgeek", "leobog", "wooting", "drunkdeer",
    "melgeek", "madlions", "mchose", "atk", "vgn", "wobkey", "rainy", "lofree", "epomaker",
    "royal kludge", "rk", "dark project", "varmilo", "leopold", "logitech", "razer", "steelseries",
    "hyperx", "asus", "rog", "corsair", "apple", "xiaomi", "huawei", "redragon", "a4tech",
    "bloody", "attack shark", "yunzii", "cidoo", "weikav", "furycube", "darmoshark", "msi",
    "gigabyte", "hp", "lenovo", "dell", "rapoo", "microsoft", "cherry", "ducky", "anne pro", "fl esports",
}

AUDIO_BRANDS = {
    "sony", "apple", "samsung", "bose", "sennheiser", "beyerdynamic", "audio-technica",
    "anker", "soundcore", "marshall", "jbl", "huawei", "xiaomi", "oneplus", "nothing",
    "google", "beats", "edifier", "moondrop", "truthear", "simgot", "7hz", "fiio", "kz",
    "tangzu", "shure", "akg", "hifiman", "meze", "audeze", "bowers & wilkins", "bang & olufsen",
    "focal", "technics", "jabra", "shokz", "hyperx", "logitech", "steelseries", "razer",
    "asus", "rog", "corsair", "epos", "creative", "philips", "ugreen", "baseus", "qcy",
    "earfun", "realme", "oppo", "vivo", "honor", "cmf", "dyson", "koss", "grado",
}
AUDIOPHILE_BRANDS = {
    "sennheiser", "beyerdynamic", "audio-technica", "moondrop", "truthear", "simgot", "7hz",
    "fiio", "shure", "akg", "hifiman", "meze", "audeze", "focal", "bowers & wilkins",
    "bang & olufsen", "technics", "grado", "koss", "sony", "bose", "apple", "samsung",
}

CTRL_BRANDS = {
    "sony", "siee", "microsoft", "xbox", "nintendo", "flydigi", "gamesir", "8bitdo", "gulikit",
    "easysmx", "machenike", "bigbig won", "mobapad", "thunderobot", "razer", "asus", "rog",
    "msi", "logitech", "thrustmaster", "moza", "fanatec", "pxn", "hori", "powera", "nacon",
    "scuf", "backbone", "turtle beach", "pdp", "steelseries", "ipega", "dareu", "beexcellent",
    "mamba", "manba", "simagic", "vkb",
}

PHONE_BRANDS = {
    "apple", "samsung", "xiaomi", "poco", "redmi", "google", "oneplus", "oppo", "vivo",
    "iqoo", "realme", "honor", "huawei", "nothing", "cmf", "motorola", "sony", "asus",
    "nubia", "redmagic", "tecno", "infinix", "meizu", "zte", "lenovo", "nokia", "hmd",
    "doogee", "ulefone", "oukitel", "blackview", "oscal", "cubot", "cat", "fairphone",
}
RUGGED_BRANDS = {"doogee", "ulefone", "oukitel", "blackview", "cubot", "cat", "unihertz", "iiif150", "hotwav", "fossibot"}

TABLET_BRANDS = {
    "apple", "samsung", "xiaomi", "redmi", "poco", "huawei", "honor", "lenovo", "oneplus",
    "oppo", "vivo", "realme", "google", "microsoft", "asus", "acer", "teclast", "alldocube",
    "blackview", "oscal", "doogee", "oukitel", "ulefone", "tcl", "chuwi", "n-one", "infinix", "tecno", "boox", "onyx",
}

CPU_BRANDS = {"amd", "intel"}
GPU_BRANDS = {
    "asus", "msi", "gigabyte", "palit", "zotac", "gainward", "inno3d", "pny", "kfa2", "galax",
    "colorful", "sapphire", "powercolor", "xfx", "asrock", "acer", "nvidia", "amd", "intel",
    "maxsun", "manli", "yeston", "biostar", "leadtek",
}
SSD_BRANDS = {
    "samsung", "kingston", "wd", "western digital", "crucial", "adata", "xpg", "lexar", "kioxia",
    "solidigm", "sk hynix", "msi", "gigabyte", "asus", "corsair", "patriot", "viper", "teamgroup",
    "team group", "transcend", "apacer", "silicon power", "netac", "hikvision", "hiksemi",
    "acer", "hp", "dell", "intel", "micron", "goodram", "pny", "seagate", "sandisk", "verbatim",
    "kingspec", "fanxiang", "movspeed", "dahua", "biwin", "predator", "exram",
}
HDD_BRANDS = {
    "western digital", "wd", "seagate", "toshiba", "hgst", "hitachi", "synology",
    "dell", "hp", "hpe", "lenovo", "ibm", "fujitsu", "cisco", "huawei",
    "hikvision", "dahua", "samsung", "lacie", "maxtor", "verbatim", "transcend",
    "adata", "silicon power",
}
MB_BRANDS = {
    "asus", "msi", "gigabyte", "asrock", "biostar", "colorful", "maxsun", "nzxt", "supermicro",
    "jginyue", "machinist", "huananzhi", "soy", "soyo", "esonic", "intel",
}
RAM_BRANDS = {
    "kingston", "g.skill", "corsair", "crucial", "adata", "xpg", "team group", "teamgroup",
    "patriot", "viper", "samsung", "sk hynix", "hynix", "micron", "lexar", "apacer",
    "transcend", "silicon power", "netac", "hiksemi", "hikvision", "acer", "predator",
    "goodram", "pny", "geil", "klevv", "biwin", "kingbank", "juhor", "asgard", "dell", "hpe",
    "lenovo", "amd", "hp", "gigabyte",
}
PSU_BRANDS = {
    "seasonic", "corsair", "be quiet!", "be quiet", "super flower", "fsp", "msi", "asus",
    "deepcool", "gigabyte", "thermaltake", "cooler master", "montech", "adata", "xpg",
    "nzxt", "lian li", "phanteks", "silverstone", "enermax", "chieftec", "cougar", "zalman",
    "pccooler", "1stplayer", "segotep", "aerocool", "gamemax", "fractal design", "asrock",
    "evga", "antec", "darkflash", "ocypus", "id-cooling",
}
COOLER_BRANDS = {
    "thermalright", "noctua", "deepcool", "arctic", "be quiet!", "be quiet", "id-cooling",
    "pccooler", "lian li", "msi", "asus", "corsair", "nzxt", "cooler master", "ekwb",
    "thermaltake", "zalman", "cougar", "phanteks", "montech", "jonsbo", "valkyrie",
    "darkflash", "scythe", "silverstone", "ocypus", "fractal design", "gigabyte",
    "aerocool", "tryx", "suds", "gamdias", "1stplayer",
}
CASE_BRANDS = {
    "lian li", "fractal design", "montech", "nzxt", "phanteks", "deepcool", "corsair",
    "be quiet!", "be quiet", "asus", "msi", "cooler master", "thermaltake", "cougar",
    "zalman", "hyte", "jonsbo", "pccooler", "darkflash", "1stplayer", "aerocool",
    "gamemax", "gamdias", "gigabyte", "antec", "silverstone", "chieftec", "xpg", "adata",
    "inwin", "bitfenix", "segotep", "geometric future", "havn", "asus rog", "tuf",
}

