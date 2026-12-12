--[[
PokeSoulLink Emulator Lua Adapter (BizHawk & DeSmuME)
=====================================================
Sincroniza a RAM Mailbox ARM9 (`SoulLinkMailbox`, 0x2060 = 8288 bytes) do
emulador Nintendo DS com um arquivo compartilhado usado por:

    python3 tools/soullink/bridge.py --backend mmap --file <MAILBOX_PATH> --relay <HOST:PORT> --room <SALA>

Variavel de ambiente opcional:
    SOULLINK_MAILBOX_FILE  -> caminho do arquivo compartilhado
                              (padrao: /tmp/pokesoullink_mailbox.bin no Linux/macOS
                               ou pokesoullink_mailbox.bin no Windows)
]]

-- ---------------------------------------------------------------------------
-- Configuracao & Constantes (espelham tools/soullink/protocol.py e a ROM)
-- ---------------------------------------------------------------------------

local DEFAULT_PATH = (package.config:sub(1, 1) == "\\")
    and "pokesoullink_mailbox.bin"
    or "/tmp/pokesoullink_mailbox.bin"

local MAILBOX_PATH = os.getenv("SOULLINK_MAILBOX_FILE") or DEFAULT_PATH

local SL_MAGIC0          = 0x424D4C53 -- "SLMB"
local SL_MAGIC1          = 0x3130584F -- "OX01"
local SL_VERSION         = 1
local SL_RING_SIZE       = 4096
local SL_MAILBOX_SIZE    = 0x2060     -- 8288 bytes
local SL_TX_OFFSET       = 0x0060
local SL_RX_OFFSET       = 0x1060

-- Offsets exatos do cabecalho SoulLinkMailbox
local OFF_MAGIC0           = 0x0000
local OFF_MAGIC1           = 0x0004
local OFF_VERSION          = 0x0008
local OFF_RING_SIZE        = 0x000A
local OFF_ROM_HEARTBEAT    = 0x000C
local OFF_BRIDGE_HEARTBEAT = 0x0010
local OFF_BRIDGE_FLAGS     = 0x0014
local OFF_ROM_FLAGS        = 0x0018
local OFF_ROOM_CODE        = 0x001C
local OFF_TX_WRITE_IDX     = 0x002C
local OFF_TX_READ_IDX      = 0x0030
local OFF_RX_WRITE_IDX     = 0x0034
local OFF_RX_READ_IDX      = 0x0038
local OFF_LOCAL_REVISION   = 0x003C
local OFF_SESSION_GEN      = 0x0054
local OFF_HEADER_END       = 0x0060

local ARM9_RAM_START     = 0x02000000
local ARM9_RAM_SIZE      = 0x00400000 -- 4 MiB Main RAM
local SCAN_INTERVAL_FRM  = 60         -- re-scan a cada ~1s enquanto aguarda ROM

-- ---------------------------------------------------------------------------
-- Camada de abstracao de memoria (BizHawk vs DeSmuME)
-- ---------------------------------------------------------------------------

local IS_BIZHAWK = (memory ~= nil and memory.read_u32_le ~= nil)
local RAM_BASE = IS_BIZHAWK and 0x00000000 or ARM9_RAM_START

if IS_BIZHAWK and memory.usememorydomain then
    pcall(memory.usememorydomain, "Main RAM")
end

local function log_msg(msg)
    local text = "[SoulLink Lua] " .. msg
    if console and console.log then
        console.log(text)
    else
        print(text)
    end
end

local function mem_read_u8(addr)
    if IS_BIZHAWK then
        return memory.read_u8(addr)
    end
    return memory.readbyteunsigned(addr)
end

local function mem_write_u8(addr, val)
    if IS_BIZHAWK then
        memory.write_u8(addr, val)
    else
        memory.writebyte(addr, val)
    end
end

local function mem_read_u16(addr)
    if IS_BIZHAWK then
        return memory.read_u16_le(addr)
    end
    return memory.readwordunsigned(addr)
end

local function mem_read_u32(addr)
    if IS_BIZHAWK then
        return memory.read_u32_le(addr)
    end
    return memory.readdwordunsigned(addr)
end

local function mem_write_u32(addr, val)
    if IS_BIZHAWK then
        memory.write_u32_le(addr, val)
    else
        memory.writedword(addr, val)
    end
end

local function mem_read_bytes(addr, len)
    if len <= 0 then
        return ""
    end
    if IS_BIZHAWK and memory.read_bytes_as_array then
        local arr = memory.read_bytes_as_array(addr, len)
        local chars = {}
        for i = 1, #arr do
            chars[i] = string.char(arr[i])
        end
        return table.concat(chars)
    end
    local chars = {}
    for i = 0, len - 1 do
        chars[i + 1] = string.char(mem_read_u8(addr + i))
    end
    return table.concat(chars)
end

local function mem_write_bytes(addr, data)
    local len = #data
    if len <= 0 then
        return
    end
    if IS_BIZHAWK and memory.write_bytes_as_array then
        local arr = {}
        for i = 1, len do
            arr[i] = string.byte(data, i)
        end
        memory.write_bytes_as_array(addr, arr)
        return
    end
    for i = 1, len do
        mem_write_u8(addr + i - 1, string.byte(data, i))
    end
end

-- ---------------------------------------------------------------------------
-- Utilitarios Little-Endian & Arquivo Compartilhado
-- ---------------------------------------------------------------------------

local function unpack_u16_le(s, pos)
    pos = pos or 1
    local b1, b2 = string.byte(s, pos, pos + 1)
    if not b2 then
        return 0
    end
    return b1 + b2 * 256
end

local function unpack_u32_le(s, pos)
    pos = pos or 1
    local b1, b2, b3, b4 = string.byte(s, pos, pos + 3)
    if not b4 then
        return 0
    end
    return b1 + b2 * 256 + b3 * 65536 + b4 * 16777216
end

local function pack_u32_le(v)
    v = math.floor(v) % 4294967296
    local b1 = v % 256
    v = math.floor(v / 256)
    local b2 = v % 256
    v = math.floor(v / 256)
    local b3 = v % 256
    v = math.floor(v / 256)
    local b4 = v % 256
    return string.char(b1, b2, b3, b4)
end

local function open_or_create_mailbox_file(path)
    local f = io.open(path, "r+b")
    if not f then
        f = io.open(path, "w+b")
        if not f then
            error("Nao foi possivel abrir/criar arquivo de mailbox: " .. path)
        end
    end
    local size = f:seek("end")
    if size < SL_MAILBOX_SIZE then
        f:seek("set", 0)
        f:write(string.rep("\0", SL_MAILBOX_SIZE))
        f:flush()
    end
    return f
end

local function file_read(f, offset, len)
    f:seek("set", offset)
    return f:read(len) or ""
end

local function file_write(f, offset, data)
    f:seek("set", offset)
    f:write(data)
end

local function is_valid_file_mailbox(f)
    local hdr = file_read(f, OFF_MAGIC0, 12)
    if #hdr < 12 then
        return false
    end
    return unpack_u32_le(hdr, 1) == SL_MAGIC0
        and unpack_u32_le(hdr, 5) == SL_MAGIC1
        and unpack_u16_le(hdr, 9) == SL_VERSION
        and unpack_u16_le(hdr, 11) == SL_RING_SIZE
end

-- Inicializa apenas campos de propriedade do Bridge (somente em arquivo novo/invalido).
local function init_bridge_fields_in_file(f)
    file_write(f, OFF_BRIDGE_HEARTBEAT, string.rep("\0", 8))  -- bridgeHeartbeat + bridgeFlags
    file_write(f, OFF_ROOM_CODE, string.rep("\0", 16))        -- roomCode[16]
    file_write(f, OFF_TX_READ_IDX, string.rep("\0", 8))       -- txReadIdx + rxWriteIdx
end

-- Sincroniza exclusivamente campos de propriedade da ROM (inclui sessionGen em 0x0054).
local function sync_rom_fields_to_file(f, mailbox_addr, rom_tx_write)
    file_write(f, OFF_MAGIC0, mem_read_bytes(mailbox_addr + OFF_MAGIC0, 16))
    file_write(f, OFF_ROM_FLAGS, mem_read_bytes(mailbox_addr + OFF_ROM_FLAGS, 4))
    file_write(f, OFF_TX_WRITE_IDX, pack_u32_le(rom_tx_write))
    file_write(f, OFF_RX_READ_IDX, mem_read_bytes(mailbox_addr + OFF_RX_READ_IDX, 4))
    file_write(
        f,
        OFF_LOCAL_REVISION,
        mem_read_bytes(mailbox_addr + OFF_LOCAL_REVISION, OFF_HEADER_END - OFF_LOCAL_REVISION)
    )
end

-- ---------------------------------------------------------------------------
-- Scan da RAM Mailbox ARM9
-- ---------------------------------------------------------------------------

local function is_valid_mailbox_at(addr)
    if mem_read_u32(addr + OFF_MAGIC0) ~= SL_MAGIC0 then
        return false
    end
    if mem_read_u32(addr + OFF_MAGIC1) ~= SL_MAGIC1 then
        return false
    end
    if mem_read_u16(addr + OFF_VERSION) ~= SL_VERSION then
        return false
    end
    if mem_read_u16(addr + OFF_RING_SIZE) ~= SL_RING_SIZE then
        return false
    end
    return true
end

local function scan_for_mailbox()
    local limit = RAM_BASE + ARM9_RAM_SIZE - SL_MAILBOX_SIZE
    for addr = RAM_BASE, limit, 4 do
        if mem_read_u32(addr) == SL_MAGIC0 then
            if is_valid_mailbox_at(addr) then
                return addr
            end
        end
    end
    return nil
end

-- ---------------------------------------------------------------------------
-- Sincronizacao por Ring Buffer (sem condicao de corrida)
-- ---------------------------------------------------------------------------

local function ring_delta(new_idx, old_idx, ring_size)
    local diff = (new_idx - old_idx) % 4294967296
    if diff == ring_size then
        return ring_size
    end
    return diff % ring_size
end

local function copy_tx_rom_to_file(f, mailbox_addr, old_idx, new_idx)
    local count = ring_delta(new_idx, old_idx, SL_RING_SIZE)
    if count <= 0 then
        return
    end
    local start = old_idx % SL_RING_SIZE
    local first_len = math.min(count, SL_RING_SIZE - start)
    local second_len = count - first_len

    local chunk1 = mem_read_bytes(mailbox_addr + SL_TX_OFFSET + start, first_len)
    file_write(f, SL_TX_OFFSET + start, chunk1)

    if second_len > 0 then
        local chunk2 = mem_read_bytes(mailbox_addr + SL_TX_OFFSET, second_len)
        file_write(f, SL_TX_OFFSET, chunk2)
    end
end

local function copy_rx_file_to_rom(f, mailbox_addr, old_idx, new_idx)
    local count = ring_delta(new_idx, old_idx, SL_RING_SIZE)
    if count <= 0 then
        return
    end
    local start = old_idx % SL_RING_SIZE
    local first_len = math.min(count, SL_RING_SIZE - start)
    local second_len = count - first_len

    local chunk1 = file_read(f, SL_RX_OFFSET + start, first_len)
    mem_write_bytes(mailbox_addr + SL_RX_OFFSET + start, chunk1)

    if second_len > 0 then
        local chunk2 = file_read(f, SL_RX_OFFSET, second_len)
        mem_write_bytes(mailbox_addr + SL_RX_OFFSET, chunk2)
    end
end

-- ---------------------------------------------------------------------------
-- Loop Principal
-- ---------------------------------------------------------------------------

local mb_file = open_or_create_mailbox_file(MAILBOX_PATH)
local mailbox_addr = nil
local last_tx_write = 0
local last_rx_write = 0
local last_session_gen = 0
local last_rom_hb = 0
local waiting_for_bridge_reset = false
local reset_file_bridge_hb = 0
local frame_counter = 0

log_msg("Iniciado (" .. (IS_BIZHAWK and "BizHawk" or "DeSmuME") .. ") -> " .. MAILBOX_PATH)
log_msg("Aguardando ROM inicializar SoulLinkMailbox ('SLMBOX01') na Main RAM...")

while true do
    frame_counter = frame_counter + 1

    if mailbox_addr == nil then
        if frame_counter % SCAN_INTERVAL_FRM == 1 then
            mailbox_addr = scan_for_mailbox()
            if mailbox_addr ~= nil then
                log_msg(string.format("Mailbox encontrada em 0x%08X!", mailbox_addr))
                local file_was_valid = is_valid_file_mailbox(mb_file)
                local rom_tx_write = mem_read_u32(mailbox_addr + OFF_TX_WRITE_IDX)
                local rom_rx_write = mem_read_u32(mailbox_addr + OFF_RX_WRITE_IDX)
                local rom_session_gen = mem_read_u32(mailbox_addr + OFF_SESSION_GEN)
                local rom_hb = mem_read_u32(mailbox_addr + OFF_ROM_HEARTBEAT)

                if not file_was_valid then
                    -- Arquivo novo/invalido: inicializa campos do Bridge com zero
                    -- e publica os campos da ROM + txBuf.
                    init_bridge_fields_in_file(mb_file)
                    local tx_all = mem_read_bytes(mailbox_addr + SL_TX_OFFSET, SL_RING_SIZE)
                    file_write(mb_file, SL_TX_OFFSET, tx_all)
                    sync_rom_fields_to_file(mb_file, mailbox_addr, rom_tx_write)
                    mb_file:flush()
                    last_tx_write = rom_tx_write
                    last_rx_write = 0
                    waiting_for_bridge_reset = false
                else
                    -- Arquivo ja inicializado (ex.: bridge Python rodando e ROM deu soft-reset):
                    -- NUNCA sobrescreve campos de propriedade do Bridge (bridgeHeartbeat,
                    -- bridgeFlags, roomCode, txReadIdx, rxWriteIdx).
                    local file_session_gen = unpack_u32_le(file_read(mb_file, OFF_SESSION_GEN, 4))
                    local file_rom_hb = unpack_u32_le(file_read(mb_file, OFF_ROM_HEARTBEAT, 4))
                    local file_bridge_hb = unpack_u32_le(file_read(mb_file, OFF_BRIDGE_HEARTBEAT, 4))
                    local file_tx_read = unpack_u32_le(file_read(mb_file, OFF_TX_READ_IDX, 4))
                    local file_rx_write = unpack_u32_le(file_read(mb_file, OFF_RX_WRITE_IDX, 4))

                    local tx_all = mem_read_bytes(mailbox_addr + SL_TX_OFFSET, SL_RING_SIZE)
                    file_write(mb_file, SL_TX_OFFSET, tx_all)
                    sync_rom_fields_to_file(mb_file, mailbox_addr, rom_tx_write)
                    mb_file:flush()

                    local session_changed = (
                        rom_session_gen ~= 0
                        and file_session_gen ~= 0
                        and rom_session_gen ~= file_session_gen
                    )
                    local hb_regressed = (
                        rom_hb < file_rom_hb
                        and (file_rom_hb - rom_hb) < 0x80000000
                    )
                    local rom_reset = session_changed
                        or hb_regressed
                        or (rom_rx_write == 0 and file_rx_write ~= 0)

                    if rom_reset and (file_tx_read ~= 0 or file_rx_write ~= 0) then
                        waiting_for_bridge_reset = true
                        reset_file_bridge_hb = file_bridge_hb
                        last_rx_write = 0
                        log_msg("Reset da ROM detectado; aguardando bridge Python resetar os indices...")
                    else
                        waiting_for_bridge_reset = false
                        last_rx_write = rom_rx_write
                    end
                    last_tx_write = rom_tx_write
                end

                last_session_gen = rom_session_gen
                last_rom_hb = rom_hb
            end
        end
    else
        if not is_valid_mailbox_at(mailbox_addr) then
            log_msg("Assinatura da mailbox perdida (reset da ROM?); voltando para scan...")
            mailbox_addr = nil
        else
            local rom_session_gen = mem_read_u32(mailbox_addr + OFF_SESSION_GEN)
            local rom_hb = mem_read_u32(mailbox_addr + OFF_ROM_HEARTBEAT)
            local session_changed = (
                rom_session_gen ~= 0
                and last_session_gen ~= 0
                and rom_session_gen ~= last_session_gen
            )
            local hb_regressed = (
                rom_hb < last_rom_hb
                and (last_rom_hb - rom_hb) < 0x80000000
            )

            -- 1) ROM -> Arquivo (apenas campos de propriedade da ROM)
            if session_changed or hb_regressed then
                log_msg(string.format(
                    "Reset da ROM detectado (sessionGen %u -> %u); coordenando com bridge...",
                    last_session_gen,
                    rom_session_gen
                ))
                local tx_all = mem_read_bytes(mailbox_addr + SL_TX_OFFSET, SL_RING_SIZE)
                file_write(mb_file, SL_TX_OFFSET, tx_all)
                local rom_tx_write = mem_read_u32(mailbox_addr + OFF_TX_WRITE_IDX)
                sync_rom_fields_to_file(mb_file, mailbox_addr, rom_tx_write)
                mb_file:flush()
                last_tx_write = rom_tx_write
                local file_tx_read = unpack_u32_le(file_read(mb_file, OFF_TX_READ_IDX, 4))
                local file_rx_write = unpack_u32_le(file_read(mb_file, OFF_RX_WRITE_IDX, 4))
                if file_tx_read ~= 0 or file_rx_write ~= 0 then
                    waiting_for_bridge_reset = true
                    reset_file_bridge_hb = unpack_u32_le(file_read(mb_file, OFF_BRIDGE_HEARTBEAT, 4))
                else
                    waiting_for_bridge_reset = false
                end
                last_rx_write = 0
            else
                local rom_tx_write = mem_read_u32(mailbox_addr + OFF_TX_WRITE_IDX)
                if rom_tx_write ~= last_tx_write then
                    copy_tx_rom_to_file(mb_file, mailbox_addr, last_tx_write, rom_tx_write)
                    last_tx_write = rom_tx_write
                end
                sync_rom_fields_to_file(mb_file, mailbox_addr, rom_tx_write)
                mb_file:flush()
            end

            last_session_gen = rom_session_gen
            last_rom_hb = rom_hb

            -- 2) Arquivo -> ROM (apenas campos de propriedade do Bridge)
            local bridge_hb_and_flags = file_read(mb_file, OFF_BRIDGE_HEARTBEAT, 8)
            if #bridge_hb_and_flags == 8 then
                mem_write_bytes(mailbox_addr + OFF_BRIDGE_HEARTBEAT, bridge_hb_and_flags)
            end

            local file_room = file_read(mb_file, OFF_ROOM_CODE, 16)
            if #file_room == 16 and string.byte(file_room, 1) ~= 0 then
                mem_write_bytes(mailbox_addr + OFF_ROOM_CODE, file_room)
            end

            local file_tx_read = unpack_u32_le(file_read(mb_file, OFF_TX_READ_IDX, 4))
            local file_rx_write = unpack_u32_le(file_read(mb_file, OFF_RX_WRITE_IDX, 4))

            if waiting_for_bridge_reset then
                local file_bridge_hb = (#bridge_hb_and_flags >= 4)
                    and unpack_u32_le(bridge_hb_and_flags, 1)
                    or 0
                local hb_delta = (file_bridge_hb - reset_file_bridge_hb) % 4294967296
                local bridge_acked = (file_tx_read == 0 and file_rx_write == 0)
                    or (hb_delta >= 2 and hb_delta < 0x80000000)
                    or (file_bridge_hb ~= 0 and file_bridge_hb < reset_file_bridge_hb)
                if bridge_acked then
                    waiting_for_bridge_reset = false
                    last_rx_write = 0
                end
            end

            if not waiting_for_bridge_reset then
                mem_write_u32(mailbox_addr + OFF_TX_READ_IDX, file_tx_read)
                if file_rx_write ~= last_rx_write then
                    copy_rx_file_to_rom(mb_file, mailbox_addr, last_rx_write, file_rx_write)
                    last_rx_write = file_rx_write
                    mem_write_u32(mailbox_addr + OFF_RX_WRITE_IDX, file_rx_write)
                end
            end
        end
    end

    emu.frameadvance()
end
