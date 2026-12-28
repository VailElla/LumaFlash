<h1 align="center">LumaFlash</h1>

<p align="center">
<strong><a href="../../README.md">简体中文</a></strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.en.md">English</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a><br>
<a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a> · <a href="README.ru.md">Русский</a> · <strong>Português</strong>
</p>

Use o LumaFlash para praticar o disparo de vários flashes na tela ou atualizar o programa interno de um flash, transmissor ou receptor. Comece com o cabo USB desconectado. Os nomes em chinês e em negrito correspondem aos botões do aplicativo.

## 1. Instale o aplicativo

Baixe apenas um arquivo. Compare a identificação SHA-256 do arquivo baixado com o valor para o mesmo nome em `SHA256SUMS` na [página de download](https://github.com/VailElla/LumaFlash/releases/tag/apps-2026.12.28.4). Se os valores forem diferentes, não abra o arquivo.

- [Mac com chip da Apple](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-macOS-arm64.dmg) — Abra o DMG, arraste o LumaFlash para Aplicativos e abra-o nessa pasta. O app tem assinatura local, sem notarização da Apple.
- [Windows x64](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Windows-x64.exe) — Salve e execute o EXE. Ele não tem assinatura do editor. Se houver bloqueio, confira a origem do arquivo e as permissões de instalação.
- [Android 8 ou posterior](https://github.com/VailElla/LumaFlash/releases/download/apps-2026.12.28.4/LumaFlash-2026.12.28.4-Android.apk) — Abra o APK assinado e siga as instruções. Para conectar equipamentos reais, o celular precisa oferecer suporte a USB OTG.

Instale a versão 2026.12.28.4 manualmente uma vez. Depois, consulte **应用更新** para verificar se há atualizações. Espere o fim das operações no equipamento antes de reabrir o app ou confirmar a instalação no Android.

## 2. Pratique sem conectar equipamentos

Abra **模拟引闪**. O transmissor controla a potência de cada grupo de flashes. Se quiser apenas praticar, pode parar aqui.

- No computador, clique em **模拟试闪**. O grupo A dispara com potência de 1/16 e o B com 1/32. Coloque B em **关闭** (desligado) e repita. Só A deve responder. Volte B para 1/32 e mude o canal desse flash para 2 em **型号与无线设置**. Clique em **对齐频道和 ID** para voltar ao canal e ao ID do transmissor.
- No Android, escolha A, toque em **全部跟随主控** para igualar o canal e o grupo e toque no raio do transmissor. Toque em um flash, mude o grupo de recepção para B e confirme em **应用**. Ele não deve responder ao próximo disparo de A. O raio de cada flash testa só aquela unidade.

É possível praticar a comunicação mesmo sem a imagem do visor. A simulação não comprova a potência real nem a compatibilidade.

## 3. Confira o modelo e o código de pareamento

O firmware é o programa que controla o equipamento. Uma versão errada pode impedir que ele ligue. Leia os [riscos](../../DISCLAIMER.md) e guarde o arquivo original e as instruções de recuperação.

1. Na carcaça ou no compartimento da bateria, confira o modelo completo, a letra do encaixe da câmera e a revisão da placa. No AD200 Pro, veja se há um adesivo Version A. No X2T, procure também marcas como Z01 ou Z02. Não escolha só pela sugestão do app ou pelo nome do arquivo.
2. Com o pareamento ativo, transmissor e receptores precisam da mesma KEY de quatro caracteres. Se baixar todo o conjunto pela internet, mantenha o padrão público `D798`. Para adicionar uma unidade a um conjunto existente, use o código dele, com 0–9 e A–F. O app aplica a alteração localmente aos downloads completos compatíveis. Ajuste o canal e o ID sem fio separadamente.
3. **X3 Pro N** — O download e a simulação não alteram o equipamento. O firmware da sapata que se conecta à câmera só muda ao gravar a versão normal ou a [versão de teste do LumaSync](../X3PRO-LUMASYNC.md) no aparelho. Para preservá-lo, use **制作增强固件 → 本机制作** no computador com um arquivo V1.14 compatível e **双芯片 TTL 试用** desativado. A transmissão por Bluetooth e a resposta das luzes reais ainda precisam de testes.

## 4. Prepare o arquivo e simule a gravação

Se aparecer [**离线固件库**](../OFFLINE_LIBRARY.md), você pode preparar o arquivo e simular a gravação sem internet nem arquivo de base. A KEY padrão é `D798`. No computador, escolha o modelo e clique em **获取并校验** na seção **使用离线固件**. No Android, mantenha **默认 KEY · D798** ou personalize o código antes de tocar em **离线选择设备**. Se a biblioteca não estiver disponível, siga as etapas on-line abaixo.

- Computador — Abra **刷写固件**, pesquise, por exemplo, `X2T S Z01` e selecione o modelo e a variante exata. Mantenha o padrão ou escolha **自定义 KEY**. Clique em **获取并校验** para baixar e verificar. Quando aparecer **文件校验通过**, clique em **模拟刷写** para testar o arquivo e as etapas.
- Android — Abra **刷写固件**. Para mudar a KEY, toque em **联网 KEY · D798**, digite o código e toque em **使用自定义**. Em **联网选择设备**, selecione o modelo e a versão. Para uso comum, escolha **普通版** se aparecer. Confira **文件详情** e toque em **模拟演练** para ver apenas uma demonstração do progresso. Se mudar a KEY, selecione o arquivo novamente.

Se já tiver o [ZIP completo](https://github.com/VailElla/LumaFlash/releases/tag/fw-26.12.28.1), extraia o arquivo `.bin`, `.dfu` ou `.fri` correto e compare o SHA-256 com o do [catálogo](https://github.com/VailElla/LumaFlash/tree/firmware). Use **已有完整固件 → 选择完整固件并校验** no computador ou **导入本机文件** no celular. A importação mantém a KEY. A criação local e o [pacote de alterações incluído](https://github.com/VailElla/LumaFlash/releases/tag/v26.12.28.1) usam `6B21`. Esse pacote exige o arquivo de base exato, uma versão aprimorada específica para o iT32 padrão e as cinco variantes do V100. Nunca grave diretamente um ZIP, um manifesto ou um arquivo `.lfp`.

## 5. Conecte e grave no equipamento

1. Garanta alimentação estável, feche outros atualizadores e siga o manual para entrar no modo de atualização. O modo de disparo USB do X3 não serve. Conecte só uma unidade com um cabo de dados e permita o acesso USB no Android.
2. Toque em **检查设备连接**. G1, G2 e G3 antigos podem informar apenas o método de atualização. Se houver divergência ou dúvida, pare aqui e não avance para a gravação. Repita a verificação após reconectar, trocar de arquivo ou passar de dois minutos no computador.
3. **Somente no Android.** Equipamentos G1, G2 e G3 antigos exigem conferência manual. Se aparecer **已核实机身型号、卡口、硬件版本与当前固件一致** na tela de conexão, confira o modelo, o encaixe e a revisão da placa. Marque essa caixa para avançar somente se tudo corresponder ao firmware.
4. Toque em **核对并写入真机** para abrir a janela de confirmação. Confira novamente o aparelho e o arquivo. Se houver divergência ou dúvida, toque em **取消**. Se tudo estiver certo, marque a caixa nessa janela apenas no computador. Nas duas plataformas, toque em **确认写入真机** para iniciar. Não desligue, retire o cabo ou feche o app até a conclusão.
5. Reinicie conforme as instruções e confira a versão e as funções. Se o estado for desconhecido, mantenha a conexão. Se a interrupção for confirmada, consulte o procedimento de recuperação antes de tentar outra vez.

[Atualização do aplicativo](../APP_UPDATES.md) · [Guia detalhado em chinês](../USAGE.zh-CN.md) · [Compilação](../FIRMWARE.md)

> [!IMPORTANT]
> Nosso tempo para manutenção é limitado. **Só tratamos de relatos de bugs e não respondemos a dúvidas de uso.** Para saber como usar o LumaFlash, consulte a documentação ou pergunte a um assistente de IA. Agradecemos a compreensão.

- [Guia de desenvolvimento](../DEVELOPMENT.zh-CN.md) · [Recursos e predefinições](../FEATURES.md) · [Disparo e exposição](../SHOOT.md)
- [Studio](../../studio/README.md) · [BLE](../../ble_bridge/README.md) · [Android](../../android_flasher/README.md)

Licença do código [GPL-3.0-or-later](../../LICENSE) · [Créditos](../../NOTICE) · [Direitos e contato](../../LEGAL.md)
