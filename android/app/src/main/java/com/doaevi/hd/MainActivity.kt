package com.doaevi.hd

import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.Toast
import android.util.Log
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.flowWithLifecycle
import androidx.lifecycle.lifecycleScope
import com.swordfish.libretrodroid.GLRetroView
import com.swordfish.libretrodroid.GLRetroViewData
import com.swordfish.libretrodroid.ShaderConfig
import com.swordfish.libretrodroid.Variable
import com.swordfish.radialgamepad.library.RadialGamePad
import com.swordfish.radialgamepad.library.config.ButtonConfig
import com.swordfish.radialgamepad.library.config.CrossConfig
import com.swordfish.radialgamepad.library.config.PrimaryDialConfig
import com.swordfish.radialgamepad.library.config.RadialGamePadConfig
import com.swordfish.radialgamepad.library.config.SecondaryDialConfig
import com.swordfish.radialgamepad.library.event.Event
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.merge
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream

class MainActivity : AppCompatActivity() {

    companion object {
        private const val ROM_NAME = "Destiny of an Emperor (VI).nes"
        private const val HD_PACK_DIR_NAME = "Destiny of an Emperor (VI)"
        private const val CORE_NAME = "libmesen_libretro_android.so"
        private const val ASSET_MARKER = "assets_sync_version.txt"
        private const val SRAM_FILE = "doae_vi.srm"
        private const val STATE_FILE = "quick_slot0.bin"
        private const val TAG_SYNC = "DoaeSync"
    }

    private lateinit var gameContainer: FrameLayout
    private lateinit var leftPadContainer: FrameLayout
    private lateinit var rightPadContainer: FrameLayout
    private lateinit var hudBar: LinearLayout
    private lateinit var loadingOverlay: LinearLayout
    private lateinit var romPickerOverlay: LinearLayout
    private lateinit var btnSpeed: Button

    private var retroView: GLRetroView? = null
    private var leftPad: RadialGamePad? = null
    private var rightPad: RadialGamePad? = null

    @Volatile
    private var isEmulationReady = false

    @Volatile
    private var hasCoreError = false

    private var isFastForward = false
    private var isPadVisible = true

    private lateinit var romDir: File
    private lateinit var systemDir: File
    private lateinit var savesDir: File

    private val romFile: File
        get() = File(romDir, ROM_NAME)

    private val sramFile: File
        get() = File(savesDir, SRAM_FILE)

    private val stateFile: File
        get() = File(savesDir, STATE_FILE)

    private val pickRomLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
            if (uri != null) {
                importRomFromUri(uri)
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableImmersiveMode()
        setContentView(R.layout.activity_main)

        gameContainer = findViewById(R.id.gameContainer)
        leftPadContainer = findViewById(R.id.leftPadContainer)
        rightPadContainer = findViewById(R.id.rightPadContainer)
        hudBar = findViewById(R.id.hudBar)
        loadingOverlay = findViewById(R.id.loadingOverlay)
        romPickerOverlay = findViewById(R.id.romPickerOverlay)
        btnSpeed = findViewById(R.id.btnSpeed)

        romDir = File(filesDir, "rom").apply { mkdirs() }
        systemDir = File(filesDir, "system").apply { mkdirs() }
        savesDir = File(filesDir, "saves").apply { mkdirs() }

        setupHudActions()
        findViewById<Button>(R.id.btnPickRom).setOnClickListener {
            pickRomLauncher.launch(arrayOf("*/*"))
        }

        lifecycleScope.launch {
            val syncError = withContext(Dispatchers.IO) {
                syncBundledAssetsIfNeeded()
            }
            loadingOverlay.visibility = View.GONE
            if (syncError != null) {
                Toast.makeText(
                    this@MainActivity,
                    "Lỗi chép HD pack: $syncError",
                    Toast.LENGTH_LONG
                ).show()
            }
            if (romFile.exists() && romFile.length() > 16) {
                startEmulator()
            } else {
                romPickerOverlay.visibility = View.VISIBLE
            }
        }
    }

    private fun enableImmersiveMode() {
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior =
                WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) {
            enableImmersiveMode()
        }
    }

    // Trả về null nếu thành công, hoặc thông báo lỗi.
    private fun syncBundledAssetsIfNeeded(): String? {
        return try {
            val pkgInfo = packageManager.getPackageInfo(packageName, 0)
            @Suppress("DEPRECATION")
            val versionStamp = "${pkgInfo.versionCode}-${pkgInfo.lastUpdateTime}"
            val markerFile = File(filesDir, ASSET_MARKER)
            val hdDestDir = File(systemDir, "HdPacks/$HD_PACK_DIR_NAME")

            val needsSync = !markerFile.exists() ||
                markerFile.readText().trim() != versionStamp ||
                !File(hdDestDir, "hires.txt").exists()

            if (!needsSync) return null

            val hdAssets = assets.list("HdPacks/$HD_PACK_DIR_NAME")
            if (!hdAssets.isNullOrEmpty()) {
                hdDestDir.deleteRecursively()
                copyAssetTree("HdPacks/$HD_PACK_DIR_NAME", hdDestDir)
            } else {
                Log.w(TAG_SYNC, "HD pack không có trong APK")
            }

            val romAssets = assets.list("rom")
            if (!romAssets.isNullOrEmpty() && romAssets.contains(ROM_NAME)) {
                copyAssetFile("rom/$ROM_NAME", romFile)
            }

            markerFile.writeText(versionStamp)
            null
        } catch (t: Throwable) {
            Log.e(TAG_SYNC, "Chép asset lỗi", t)
            File(systemDir, "HdPacks/$HD_PACK_DIR_NAME").deleteRecursively()
            File(filesDir, ASSET_MARKER).delete()
            "${t.javaClass.simpleName}: ${t.message}"
        }
    }

    private fun copyAssetTree(assetPath: String, destDir: File) {
        val entries = assets.list(assetPath) ?: return
        if (entries.isEmpty()) {
            copyAssetFile(assetPath, destDir)
            return
        }
        destDir.mkdirs()
        for (name in entries) {
            copyAssetTree("$assetPath/$name", File(destDir, name))
        }
    }

    private fun copyAssetFile(assetPath: String, destFile: File) {
        destFile.parentFile?.mkdirs()
        assets.open(assetPath).use { input ->
            FileOutputStream(destFile).use { output ->
                input.copyTo(output, bufferSize = 65536)
            }
        }
    }

    private fun importRomFromUri(uri: Uri) {
        loadingOverlay.visibility = View.VISIBLE
        romPickerOverlay.visibility = View.GONE
        lifecycleScope.launch {
            val valid = withContext(Dispatchers.IO) {
                val tmp = File(romDir, "$ROM_NAME.tmp")
                contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(tmp).use { output ->
                        input.copyTo(output, bufferSize = 65536)
                    }
                } ?: return@withContext false

                val header = ByteArray(4)
                tmp.inputStream().use { it.read(header) }
                val isNes = header.size == 4 &&
                    header[0] == 'N'.code.toByte() &&
                    header[1] == 'E'.code.toByte() &&
                    header[2] == 'S'.code.toByte() &&
                    header[3] == 0x1A.toByte()

                if (!isNes) {
                    tmp.delete()
                    return@withContext false
                }
                if (romFile.exists()) romFile.delete()
                tmp.renameTo(romFile)
            }

            loadingOverlay.visibility = View.GONE
            if (valid) {
                startEmulator()
            } else {
                romPickerOverlay.visibility = View.VISIBLE
                Toast.makeText(
                    this@MainActivity,
                    "File không phải ROM NES hợp lệ (.nes)",
                    Toast.LENGTH_LONG
                ).show()
            }
        }
    }

    private fun startEmulator() {
        if (retroView != null) return

        val savedSram = if (sramFile.exists()) sramFile.readBytes() else null
        val data = GLRetroViewData(this).apply {
            coreFilePath = CORE_NAME
            gameFilePath = romFile.absolutePath
            systemDirectory = systemDir.absolutePath
            savesDirectory = savesDir.absolutePath
            variables = arrayOf(
                Variable("mesen_hdpacks", "enabled"),
                Variable("mesen_overscan_vertical", "None"),
                Variable("mesen_overscan_horizontal", "None"),
                Variable("mesen_shift_buttons_clockwise", "disabled")
            )
            saveRAMState = savedSram
            shader = ShaderConfig.Sharp
            rumbleEventsEnabled = false
            preferLowLatencyAudio = true
        }

        val view = GLRetroView(this, data)
        retroView = view
        lifecycle.addObserver(view)

        gameContainer.addView(
            view,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            ).apply {
                gravity = Gravity.CENTER
            }
        )

        hudBar.visibility = View.VISIBLE
        setupVirtualGamePad(view)

        lifecycleScope.launch {
            view.getGLRetroEvents()
                .flowWithLifecycle(lifecycle, Lifecycle.State.CREATED)
                .collect { event ->
                    if (event is GLRetroView.GLRetroEvents.SurfaceCreated) {
                        isEmulationReady = true
                    }
                }
        }

        lifecycleScope.launch {
            view.getGLRetroErrors()
                .flowWithLifecycle(lifecycle, Lifecycle.State.CREATED)
                .collect { errorCode ->
                    hasCoreError = true
                    Toast.makeText(
                        this@MainActivity,
                        "Lỗi khởi tạo core Mesen (mã $errorCode)",
                        Toast.LENGTH_LONG
                    ).show()
                }
        }
    }

    private fun setupVirtualGamePad(view: GLRetroView) {
        val leftConfig = RadialGamePadConfig(
            sockets = 12,
            primaryDial = PrimaryDialConfig.Cross(
                CrossConfig(
                    id = GLRetroView.MOTION_SOURCE_DPAD,
                    useDiagonals = false
                )
            ),
            secondaryDials = listOf(
                SecondaryDialConfig.SingleButton(
                    index = 2,
                    scale = 1f,
                    distance = 0f,
                    buttonConfig = ButtonConfig(
                        id = KeyEvent.KEYCODE_BUTTON_SELECT,
                        label = "SELECT"
                    )
                )
            )
        )

        val rightConfig = RadialGamePadConfig(
            sockets = 12,
            primaryDial = PrimaryDialConfig.PrimaryButtons(
                dials = listOf(
                    ButtonConfig(
                        id = KeyEvent.KEYCODE_BUTTON_A,
                        label = "A"
                    ),
                    ButtonConfig(
                        id = KeyEvent.KEYCODE_BUTTON_B,
                        label = "B"
                    )
                ),
                rotationInDegrees = -25f
            ),
            secondaryDials = listOf(
                SecondaryDialConfig.SingleButton(
                    index = 4,
                    scale = 1f,
                    distance = 0f,
                    buttonConfig = ButtonConfig(
                        id = KeyEvent.KEYCODE_BUTTON_START,
                        label = "START"
                    )
                )
            )
        )

        val left = RadialGamePad(leftConfig, 8f, this).apply {
            gravityX = -1f
            gravityY = 1f
        }
        val right = RadialGamePad(rightConfig, 8f, this).apply {
            gravityX = 1f
            gravityY = 1f
        }
        leftPad = left
        rightPad = right

        leftPadContainer.addView(left)
        rightPadContainer.addView(right)

        lifecycleScope.launch {
            merge(left.events(), right.events())
                .flowWithLifecycle(lifecycle, Lifecycle.State.RESUMED)
                .collect { event ->
                    when (event) {
                        is Event.Button -> view.sendKeyEvent(event.action, event.id)
                        is Event.Direction -> view.sendMotionEvent(event.id, event.xAxis, event.yAxis)
                    }
                }
        }
    }

    private fun setupHudActions() {
        findViewById<Button>(R.id.btnSave).setOnClickListener {
            val view = retroView ?: return@setOnClickListener
            if (!isEmulationReady || hasCoreError) return@setOnClickListener
            lifecycleScope.launch(Dispatchers.IO) {
                val ok = runCatching {
                    val state = view.serializeState()
                    stateFile.writeBytes(state)
                    val sram = view.serializeSRAM()
                    if (sram.isNotEmpty()) {
                        sramFile.writeBytes(sram)
                    }
                }.isSuccess
                withContext(Dispatchers.Main) {
                    Toast.makeText(
                        this@MainActivity,
                        if (ok) "Đã lưu nhanh!" else "Lưu thất bại",
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        }

        findViewById<Button>(R.id.btnLoad).setOnClickListener {
            val view = retroView ?: return@setOnClickListener
            if (!isEmulationReady || hasCoreError) return@setOnClickListener
            if (!stateFile.exists()) {
                Toast.makeText(this, "Chưa có bản lưu nhanh", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            lifecycleScope.launch(Dispatchers.IO) {
                val ok = runCatching {
                    val bytes = stateFile.readBytes()
                    view.unserializeState(bytes)
                }.getOrDefault(false)
                withContext(Dispatchers.Main) {
                    Toast.makeText(
                        this@MainActivity,
                        if (ok) "Đã tải lại!" else "Tải thất bại",
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        }

        btnSpeed.setOnClickListener {
            val view = retroView ?: return@setOnClickListener
            isFastForward = !isFastForward
            view.frameSpeed = if (isFastForward) 2 else 1
            btnSpeed.text = if (isFastForward) "2x" else "1x"
        }

        findViewById<Button>(R.id.btnPad).setOnClickListener {
            isPadVisible = !isPadVisible
            val visibility = if (isPadVisible) View.VISIBLE else View.GONE
            leftPadContainer.visibility = visibility
            rightPadContainer.visibility = visibility
        }

        findViewById<Button>(R.id.btnReset).setOnClickListener {
            val view = retroView ?: return@setOnClickListener
            if (!isEmulationReady || hasCoreError) return@setOnClickListener
            lifecycleScope.launch(Dispatchers.IO) {
                runCatching { view.reset() }
            }
        }
    }

    override fun onPause() {
        val view = retroView
        if (view != null && isEmulationReady && !hasCoreError) {
            runCatching {
                val sram = view.serializeSRAM()
                if (sram.isNotEmpty()) {
                    sramFile.writeBytes(sram)
                }
            }
        }
        super.onPause()
    }

    override fun onGenericMotionEvent(event: MotionEvent?): Boolean {
        val view = retroView
        if (view != null && event != null) {
            view.sendMotionEvent(
                GLRetroView.MOTION_SOURCE_DPAD,
                event.getAxisValue(MotionEvent.AXIS_HAT_X),
                event.getAxisValue(MotionEvent.AXIS_HAT_Y),
                0
            )
            view.sendMotionEvent(
                GLRetroView.MOTION_SOURCE_ANALOG_LEFT,
                event.getAxisValue(MotionEvent.AXIS_X),
                event.getAxisValue(MotionEvent.AXIS_Y),
                0
            )
        }
        return super.onGenericMotionEvent(event)
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        val view = retroView
        if (view != null && event != null && !isSystemKey(keyCode)) {
            view.sendKeyEvent(event.action, keyCode)
        }
        return super.onKeyDown(keyCode, event)
    }

    override fun onKeyUp(keyCode: Int, event: KeyEvent?): Boolean {
        val view = retroView
        if (view != null && event != null && !isSystemKey(keyCode)) {
            view.sendKeyEvent(event.action, keyCode)
        }
        return super.onKeyUp(keyCode, event)
    }

    private fun isSystemKey(keyCode: Int): Boolean {
        return keyCode == KeyEvent.KEYCODE_BACK ||
            keyCode == KeyEvent.KEYCODE_VOLUME_UP ||
            keyCode == KeyEvent.KEYCODE_VOLUME_DOWN ||
            keyCode == KeyEvent.KEYCODE_VOLUME_MUTE
    }
}
