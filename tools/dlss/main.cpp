#include <d3d11.h>
#include <dxgi.h>
#include <wrl/client.h>
#include <fcntl.h>
#include <io.h>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <vector>

#include "nvsdk_ngx_helpers.h"

using Microsoft::WRL::ComPtr;

static void require(bool success, const char* operation, unsigned long code = 0) {
    if (!success) {
        char number[16];
        std::snprintf(number, sizeof(number), "0x%08lx", code);
        throw std::runtime_error(std::string(operation) + " (" + number + ")");
    }
}

static void check_hr(HRESULT result, const char* operation) {
    require(SUCCEEDED(result), operation, static_cast<unsigned long>(result));
}

static void check_ngx(NVSDK_NGX_Result result, const char* operation) {
    require(NVSDK_NGX_SUCCEED(result), operation, static_cast<unsigned long>(result));
}

struct Dlss {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    NVSDK_NGX_Parameter* params = nullptr;
    NVSDK_NGX_Handle* feature = nullptr;
    bool initialized = false;

    ~Dlss() {
        if (feature) NVSDK_NGX_D3D11_ReleaseFeature(feature);
        if (params) NVSDK_NGX_D3D11_DestroyParameters(params);
        if (initialized) NVSDK_NGX_D3D11_Shutdown1(device.Get());
    }

    void open(const std::filesystem::path& runtime, unsigned width, unsigned height,
            unsigned output_width, unsigned output_height) {
        ComPtr<IDXGIFactory1> factory;
        check_hr(CreateDXGIFactory1(IID_PPV_ARGS(&factory)), "CreateDXGIFactory1");
        ComPtr<IDXGIAdapter1> adapter;
        for (UINT index = 0;; ++index) {
            const auto result = factory->EnumAdapters1(index, adapter.ReleaseAndGetAddressOf());
            if (result == DXGI_ERROR_NOT_FOUND) break;
            check_hr(result, "EnumAdapters1");
            DXGI_ADAPTER_DESC1 desc{};
            check_hr(adapter->GetDesc1(&desc), "GetDesc1");
            if (desc.VendorId != 0x10de || (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)) continue;
            if (SUCCEEDED(D3D11CreateDevice(adapter.Get(), D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0,
                    nullptr, 0, D3D11_SDK_VERSION, &device, nullptr, &context))) break;
        }
        require(device != nullptr, "No NVIDIA D3D11 adapter");

        const auto cache = runtime / "cache";
        std::filesystem::create_directories(cache);
        const wchar_t* paths[] = {runtime.c_str()};
        NVSDK_NGX_FeatureCommonInfo info{};
        info.PathListInfo.Path = paths;
        info.PathListInfo.Length = 1;
        check_ngx(NVSDK_NGX_D3D11_Init_with_ProjectID("892e425e-4fbd-4c6b-9945-59cded6ca9c3",
            NVSDK_NGX_ENGINE_TYPE_CUSTOM, "1.0", cache.c_str(), device.Get(), &info), "NGX D3D11 init");
        initialized = true;
        check_ngx(NVSDK_NGX_D3D11_GetCapabilityParameters(&params), "NGX capability parameters");
        int available = 0;
        check_ngx(params->Get(NVSDK_NGX_Parameter_SuperSampling_Available, &available), "NGX DLSS capability");
        require(available == 1, "DLSS Super Resolution unavailable on this GPU or driver");

        NVSDK_NGX_DLSS_Create_Params create{};
        create.Feature.InWidth = width;
        create.Feature.InHeight = height;
        create.Feature.InTargetWidth = output_width;
        create.Feature.InTargetHeight = output_height;
        create.Feature.InPerfQualityValue = NVSDK_NGX_PerfQuality_Value_MaxPerf;
        create.InFeatureCreateFlags = NVSDK_NGX_DLSS_Feature_Flags_MVLowRes;
        check_ngx(NGX_D3D11_CREATE_DLSS_EXT(context.Get(), &feature, params, &create), "NGX create DLSS Super Resolution");
        DXGI_ADAPTER_DESC1 desc{};
        check_hr(adapter->GetDesc1(&desc), "GetDesc1");
        std::fprintf(stderr, "NGX DLSS Super Resolution ready (NVIDIA device %04x, %ux%u -> %ux%u)\n",
            desc.DeviceId, width, height, output_width, output_height);
    }

    ComPtr<ID3D11Texture2D> texture(unsigned width, unsigned height, DXGI_FORMAT format,
            D3D11_USAGE usage, unsigned bind, const void* data = nullptr, unsigned pitch = 0) const {
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = width;
        desc.Height = height;
        desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
        desc.Format = format;
        desc.Usage = usage;
        desc.BindFlags = bind;
        desc.CPUAccessFlags = usage == D3D11_USAGE_STAGING ? D3D11_CPU_ACCESS_READ : 0;
        const D3D11_SUBRESOURCE_DATA initial{data, pitch, 0};
        ComPtr<ID3D11Texture2D> resource;
        check_hr(device->CreateTexture2D(&desc, data ? &initial : nullptr, &resource), "CreateTexture2D");
        return resource;
    }
};

static void process(Dlss& dlss, unsigned width, unsigned height, unsigned output_width, unsigned output_height) {
    const unsigned input_pitch = width * 4;
    const unsigned output_pitch = output_width * 4;
    const auto pixels = static_cast<size_t>(width) * height;
    std::vector<unsigned char> input(pixels * 4);
    std::vector<unsigned char> output(static_cast<size_t>(output_pitch) * output_height);
    std::vector<float> constant(pixels * 2, 0.0f);
    const auto color_format = DXGI_FORMAT_R8G8B8A8_UNORM;
    const auto color = dlss.texture(width, height, color_format, D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE);
    const auto motion = dlss.texture(width, height, DXGI_FORMAT_R32G32_FLOAT, D3D11_USAGE_IMMUTABLE,
        D3D11_BIND_SHADER_RESOURCE, constant.data(), width * 8);
    const auto depth = dlss.texture(width, height, DXGI_FORMAT_R32_FLOAT, D3D11_USAGE_IMMUTABLE,
        D3D11_BIND_SHADER_RESOURCE, constant.data(), width * 4);
    const auto target = dlss.texture(output_width, output_height, color_format, D3D11_USAGE_DEFAULT,
        D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS);
    const auto readback = dlss.texture(output_width, output_height, color_format, D3D11_USAGE_STAGING, 0);

    NVSDK_NGX_D3D11_DLSS_Eval_Params params{};
    params.Feature.pInColor = color.Get();
    params.Feature.pInOutput = target.Get();
    params.pInDepth = depth.Get();
    params.pInMotionVectors = motion.Get();
    params.InRenderSubrectDimensions = {width, height};
    // Decoded frames have no render jitter, geometric motion vectors or depth.
    params.InReset = 1;

    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    unsigned frames = 0;
    while (const auto bytes = std::fread(input.data(), 1, input.size(), stdin)) {
        require(bytes == input.size(), "Incomplete RGBA input frame");
        dlss.context->UpdateSubresource(color.Get(), 0, nullptr, input.data(), input_pitch, 0);
        check_ngx(NGX_D3D11_EVALUATE_DLSS_EXT(dlss.context.Get(), dlss.feature, dlss.params, &params), "NGX evaluate DLSS");
        dlss.context->CopyResource(readback.Get(), target.Get());
        D3D11_MAPPED_SUBRESOURCE mapped{};
        check_hr(dlss.context->Map(readback.Get(), 0, D3D11_MAP_READ, 0, &mapped), "Map DLSS output");
        const auto* source = static_cast<const unsigned char*>(mapped.pData);
        for (unsigned row = 0; row < output_height; ++row) {
            std::memcpy(output.data() + static_cast<size_t>(row) * output_pitch,
                source + static_cast<size_t>(row) * mapped.RowPitch, output_pitch);
        }
        dlss.context->Unmap(readback.Get(), 0);
        require(std::fwrite(output.data(), 1, output.size(), stdout) == output.size(), "Write DLSS frame");
        ++frames;
    }
    require(!std::ferror(stdin) && frames > 0, "Read DLSS input");
    require(std::fflush(stdout) == 0, "Flush DLSS output");
    std::fprintf(stderr, "NGX evaluated %u frames\n", frames);
}

int wmain(int argc, wchar_t** argv) {
    try {
        const bool probe = argc == 2 && std::wstring(argv[1]) == L"--probe";
        require(probe || argc == 3 || argc == 5, "Usage: minimax-dlss --probe | WIDTH HEIGHT [OUTPUT_WIDTH OUTPUT_HEIGHT]");
        const auto width = probe ? 320ul : std::stoul(argv[1]);
        const auto height = probe ? 240ul : std::stoul(argv[2]);
        require(width >= 16 && height >= 16 && width <= 4096 && height <= 4096,
            "Input must be 16 to 4096 pixels per side");
        const auto output_width = argc == 5 ? std::stoul(argv[3]) : width * 2;
        const auto output_height = argc == 5 ? std::stoul(argv[4]) : height * 2;
        require(output_width >= width && output_height >= height && output_width <= 8192 && output_height <= 8192,
            "Output must be at least the input size and at most 8192 pixels per side");
        Dlss dlss;
        dlss.open(std::filesystem::absolute(argv[0]).parent_path(), width, height, output_width, output_height);
        if (!probe) process(dlss, width, height, output_width, output_height);
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "DLSS: %s\n", error.what());
        return 1;
    }
}
