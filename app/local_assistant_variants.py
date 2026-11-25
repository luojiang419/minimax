"""助手模型可选 GGUF 版本。文件大小和 SHA-256 固定到上游版本。"""

SOURCES = {
    "filvyb/Qwen3.5-9B-heretic-v2-GGUF": "1ea5060b658fdb7384cda09915d8432bb796165a",
    "lmstudio-community/GLM-4.6V-Flash-GGUF": "0d2c381a02c72fa432f41729b007b3e507ad3e7c",
    "lmstudio-community/Qwen3-VL-4B-Instruct-GGUF": "9eaf9988fe9b5e33541dc614622c36d5e90dd509",
    "lmstudio-community/Qwen3.5-9B-GGUF": "1379f25c6b505a3fc737bd7818cb09389cf807c1",
    "tpnlabs/Qwen3.5-9B-heretic-v2-TPN-GGUF": "187b5453e0791afc1f412edb66d1695b15a2bb2b",
    "unsloth/GLM-4.6V-Flash-GGUF": "c78a0727cb5ee489db2f218a212f613943023ee8",
    "unsloth/Qwen3-4B-Instruct-2507-GGUF": "a06e946bb6b655725eafa393f4a9745d460374c9",
    "unsloth/Qwen3-8B-GGUF": "a6adef130ffb23ddaf1a62fec9dced968c9bc482",
    "unsloth/Qwen3-VL-4B-Instruct-GGUF": "00c00da0690c4b14b5539b02c4ea5d7c9102b35e",
    "unsloth/Qwen3.5-9B-GGUF": "3885219b6810b007914f3a7950a8d1b469d598a5",
}

FAMILIES = {
    "qwen35-9b-heretic": "Qwen3.5-9B Heretic v2",
    "qwen35-9b-q4": "Qwen3.5 9B",
    "qwen3-4b-instruct": "Qwen3 4B Instruct · 轻量",
    "qwen3-8b": "Qwen3 8B",
    "qwen3vl-4b-q4": "Qwen3-VL 4B",
    "glm46v-flash-q4-k-m": "GLM-4.6V Flash",
}

# 默认版和已发布的旧版本继续使用原来的 ID 和本地文件。
EXISTING = {
    "qwen35-9b-heretic": ("qwen35-9b-heretic", "Q4_K_M"),
    "qwen35-9b-q4": ("qwen35-9b-q4", "Q4_K_M"),
    "qwen35-9b-q8": ("qwen35-9b-q4", "Q8_0"),
    "qwen3-4b-instruct": ("qwen3-4b-instruct", "Q4_K_M"),
    "qwen3-8b": ("qwen3-8b", "Q4_K_M"),
    "qwen3vl-4b-q4": ("qwen3vl-4b-q4", "Q4_K_M"),
    "qwen3vl-4b-q8": ("qwen3vl-4b-q4", "Q8_0"),
    "glm46v-flash-q6": ("glm46v-flash-q4-k-m", "Q6_K"),
}

# 家族、版本 ID 前缀、文件名前缀、上游仓库、视觉组件、权重文件。
VARIANTS = (
    ("qwen35-9b-heretic", "qwen35-9b-heretic", "Qwen3.5-9B-heretic-v2",
     "tpnlabs/Qwen3.5-9B-heretic-v2-TPN-GGUF", "qwen35-9b-heretic-mmproj", (
        ("IQ4_XS", 5196440288, "e0963eacadfd5064f373880cefa142b86278bd3da0b6878bcf4cbbe59f98e465", "master"),
        ("Q8_0", 9527501312, "c8da9210e1e71af532f2e8cb625d3f41da106828af26f8bd1354a8d6490b00ea", "master"),
    )),
    ("qwen35-9b-heretic", "qwen35-9b-heretic", "Qwen3.5-9B-heretic-v2",
     "filvyb/Qwen3.5-9B-heretic-v2-GGUF", "qwen35-heretic-filvyb-mmproj", (
        ("Q2_K", 3638518720, "0f15d9b45332a471e8e70ad19e1890a20a35056f0be0afe52127eac401b80f03", "master"),
        ("Q3_K_M", 4616184768, "fae9113687f2ec2970cf11d55d8ee3bdd233b2bf7264b81ccd2c9732c42cfcab", "master"),
        ("Q5_K_M", 6522004416, "f50b1fab017365d0b782e9d6a878a8953eb35d84929f3c081eb81696fca7da4d", "master"),
        ("Q6_K", 7359259584, "63a2e458cdad5a2b9c54258f7b3c3e912b14bbaf03855340f75891285ad00d9e", "master"),
        ("BF16", 17920697280, "97d1f8f71135272beff5f248436f8984fc6914942cb94d2014d3de7ee6f6c460", "master"),
    )),
    ("qwen35-9b-q4", "qwen35-9b", "Qwen3.5-9B",
     "unsloth/Qwen3.5-9B-GGUF", "qwen35-9b-mmproj", (
        ("UD-Q2_K_XL", 4121781472, "fcea605227c939525a4145349a082f603d7e5df639be3d88b7aa1e883517552c", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
        ("Q3_K_M", 4673643744, "8fed90306e4f019e2bf35f3766470b7bc59ea1a9dae00f5ceb20b43cb5514393", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
        ("IQ4_XS", 5168653536, "7e918aeca06c52bcb528ea6b04b4ec957e75ee8c0a73138854c0dfcf371ea429", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
        ("Q5_K_M", 6577841376, "dc2a39aef291f91a9116ad214058da0d86eb648743a124bd8c333787c4b9c91c", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
        ("Q6_K", 7458301152, "91898433cf5ce0a8f45516a4cc3e9343b6e01d052d01f684309098c66a326c59", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
        ("BF16", 17920697312, "daebe40eeea7057c1cdf35ac56d13f507d8bf12171bbb7a6b6b0d3f05439159a", "ae90f0d1c1be2b9250b0ef68265615f6fe3c777b"),
    )),
    ("qwen3-4b-instruct", "qwen3-4b-instruct", "Qwen3-4B-Instruct-2507",
     "unsloth/Qwen3-4B-Instruct-2507-GGUF", None, (
        ("Q2_K", 1669500000, "f7ed2f57713ad29e1a4ec093be0cdf3d7fd31e137e8fd4fc3edcfd04a5267862", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
        ("Q3_K_M", 2075618400, "9c6e0763577125a994a9bea0bbd7a737ac4498b8a6a4e0f788727553af1806c9", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
        ("IQ4_XS", 2270751840, "cfd15a69e4801abfa16f0263b77ffbf97cbb8af67782a70cc95cf627b3dfa27d", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
        ("Q5_K_M", 2889514080, "5bde5e9d883622acb02bf77fe7dcbc56a8b9a9ad4be78a72ca23a532658b4ecb", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
        ("Q6_K", 3306261600, "cd7b21b38b3e71400587c184b6a9b04d3beb4d13fdae6464d4075dee4f1bc5ad", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
        ("Q8_0", 4280405600, "391c1e410fd9f4cf2de2b510273b56a84c19ce18f4fa3bfb3774031dac4ef068", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
        ("F16", 8051285344, "336228a2810f17724ecd6e9e2e40e8381eee81e886316fee311ade2899c31030", "0b0406b39725d752255ffeb48f102c66f98e14aa"),
    )),
    ("qwen3-8b", "qwen3-8b", "Qwen3-8B",
     "unsloth/Qwen3-8B-GGUF", None, (
        ("Q2_K", 3281733440, "7226e0183d31dca14d81c6f799ada2944be62160b8b7549a70254fba4124a5cf", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
        ("Q3_K_M", 4124161856, "4924cf38a3b3c4b27ead5ccb93e27027f9418738506ac50a24a70dfe8581a007", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
        ("IQ4_XS", 4581287744, "30a433372c4c986754e30cfaa05848ab78896d38d34b6b275b24c409857801cb", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
        ("Q5_K_M", 5851113280, "159c694b93271e4edc1dc2a305b10cf981032c8f3035a7da00973312f0331504", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
        ("Q6_K", 6725900096, "0eaec718fdeab0f429dfa0ec481c090388811f5e63785ddb582292f4ef3c3827", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
        ("Q8_0", 8709519168, "0cfbf745760f07a76ddeb358dd025a27f2e11d1ca9c9a4169a373d52990fe86e", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
        ("BF16", 16388044384, "5e416a2020fe63e76ea13c8979be35fc6070aaf3578f7876400c55c2f5c3eb30", "c2f559f08ee5632ae0584b99606fd90a4922a805"),
    )),
    ("qwen3vl-4b-q4", "qwen3vl-4b", "Qwen3-VL-4B-Instruct",
     "lmstudio-community/Qwen3-VL-4B-Instruct-GGUF", "qwen3vl-4b-mmproj", (
        ("Q6_K", 3306262048, "136634cc8573e51d584f5980ce5ded6e9943ededf2b635660666baefdec8ba68", "a7554261b858ba0f9a85d7602e9e3f370884035e"),
    )),
    ("qwen3vl-4b-q4", "qwen3vl-4b", "Qwen3-VL-4B-Instruct",
     "unsloth/Qwen3-VL-4B-Instruct-GGUF", "qwen3vl-4b-unsloth-mmproj", (
        ("Q2_K", 1669501216, "ae83f794643a052e1e1377f23ab86467ce34de7e244eb295742115326074aabb", "5da8ed1858d076b51222062cd3724e154bbd13e3"),
        ("Q3_K_M", 2075619616, "dbd433aa20e3b47c8967ed37871544dd497699815d1b0ad1ffa9c6fb214b32ea", "5da8ed1858d076b51222062cd3724e154bbd13e3"),
        ("IQ4_XS", 2270753056, "011018e3aba055a9250f9fb11efdeebfb6805df767922bfdb91607fce866416c", "5da8ed1858d076b51222062cd3724e154bbd13e3"),
        ("Q5_K_M", 2889515296, "29b491c682da5db4268e30662337ccac18846c8e491ea4ffe466b18f46b8c162", "5da8ed1858d076b51222062cd3724e154bbd13e3"),
        ("BF16", 8051286560, "ee0c02954276cedd46a41ae159345cfee998954487a9566d8540b2ccdf639eec", "5da8ed1858d076b51222062cd3724e154bbd13e3"),
    )),
    ("glm46v-flash-q4-k-m", "glm46v-flash", "GLM-4.6V-Flash",
     "lmstudio-community/GLM-4.6V-Flash-GGUF", "glm46v-mmproj", (
        ("Q4_K_M", 6166577888, "71a9a5a518482637caa3422920a36f1676a9e1242c69e6a0bfbf02c8c4e8211c", "e2ac8d7cbff4a681c34a2f7f117578d2b32b5251"),
        ("Q8_0", 9999614688, "f48c6b8ba444dab2ce4060d3282349e3f0c0f0d056094650262f19153ea0c73f", "e2ac8d7cbff4a681c34a2f7f117578d2b32b5251"),
    )),
    ("glm46v-flash-q4-k-m", "glm46v-flash", "GLM-4.6V-Flash",
     "unsloth/GLM-4.6V-Flash-GGUF", "glm46v-unsloth-mmproj", (
        ("Q2_K", 4006348384, "237f13f2d5e128f0b6c815cb8e43767f0965d82efa9292cb8ead5c0a470542cd", "d383783aa6f3e2deb700d21e93cd4677a1dbf82b"),
        ("Q3_K_M", 4974511712, "44d20d36df429a7c77c91d6b3d9830d4169d5b03804355d4ffd0aa6bceed6c87", "d383783aa6f3e2deb700d21e93cd4677a1dbf82b"),
        ("IQ4_XS", 5281678944, "23ea7196ed6f595c44591266a1b4b90d56db5a66c5223d49a41a587b81ace35d", "d383783aa6f3e2deb700d21e93cd4677a1dbf82b"),
        ("Q5_K_M", 7050921568, "6f57c86b70df9070a7c516e689e05236776da09dd20dd2fadbcf2285320674c4", "d383783aa6f3e2deb700d21e93cd4677a1dbf82b"),
        ("BF16", 18811585888, "ae16d59cc54631c619bb83238af25b169de77d6549eeaa4a89e1ca8f318a4bc0", "d383783aa6f3e2deb700d21e93cd4677a1dbf82b"),
    )),
)

# 索引中的本地文件名可以和镜像或上游文件名不同。
PROJECTORS = (
    ("qwen35-heretic-filvyb-mmproj", "Qwen3.5-9B Heretic v2 · filvyb 视觉组件",
     "filvyb/Qwen3.5-9B-heretic-v2-GGUF", "mmproj-Qwen3.5-9b-heretic-v2-F16.gguf",
     "mmproj-Qwen3.5-9B-heretic-v2-filvyb-F16.gguf", "Apache-2.0", 918166080,
     "0785ab4ef9f6e1596262b4058a09f10c9f35a054ab87c931b1e2f87106f6055f", "master"),
    ("qwen3vl-4b-unsloth-mmproj", "Qwen3-VL 4B · Unsloth 视觉组件",
     "unsloth/Qwen3-VL-4B-Instruct-GGUF", "mmproj-F16.gguf",
     "mmproj-Qwen3-VL-4B-Instruct-Unsloth-F16.gguf", "Apache-2.0", 836180640,
     "1b9f4e92f0fbda14d7d7b58baed86039b8a980fe503d9d6a9393f25c0028f1fc", "5da8ed1858d076b51222062cd3724e154bbd13e3"),
    ("glm46v-unsloth-mmproj", "GLM-4.6V Flash · Unsloth 视觉组件",
     "unsloth/GLM-4.6V-Flash-GGUF", "mmproj-F16.gguf",
     "mmproj-GLM-4.6V-Flash-Unsloth-F16.gguf", "MIT", 1786960000,
     "cbdf92acdfd2cbe3db4a94141d5e9dc60aa39bd7d365da5b3e3bc7366b007761", "ff0bfc372f1b6344c5d1a08a5836c29596b1feb6"),
)
