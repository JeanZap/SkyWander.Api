# Comissionamento da montagem

Faça isto uma vez depois de instalar, e de novo sempre que mudar a fiação, os drivers ou a
redução. O objetivo é garantir que o software e a mecânica concordam sobre **sentido dos eixos**
e **posição home**. Os comandos abaixo rodam no Raspberry Pi.

Antes de começar, pare o serviço para liberar os pinos:

```bash
sudo systemctl stop skywander
```

## 1. Convenção usada (igual ao OnStepX)

- **Eixo 1 (RA)**: ângulo de instrumento = ângulo horário no lado *leste* do pilar
  (telescópio apontando para o céu oeste). No lado *oeste*, eixo 1 = ângulo horário + 180°.
- **Eixo 2 (DEC)**: no lado leste, eixo 2 = declinação. No lado oeste ele espelha:
  `180° − dec` (hemisfério norte) ou `−180° − dec` (hemisfério sul).
- **Home** (padrão): eixo 1 = 90°, eixo 2 = ±90°, ou seja, telescópio apontando para o polo
  celeste visível (polo sul aqui) e **contrapeso para baixo**.

## 2. Sentido dos eixos

Com a montagem na home (polo, contrapeso para baixo):

```bash
skywander diag jog ra 10 --config /etc/skywander/config.toml
```

Um movimento **positivo** do eixo 1 aumenta o ângulo horário: a montagem gira como o céu,
para **oeste**, acompanhando as estrelas.
Se girou para o outro lado, ajuste `reversed = true` em `[axes.ra]` e repita.

```bash
skywander diag jog dec 10 --config /etc/skywander/config.toml
```

No hemisfério sul, partindo da home (eixo 2 = −90°), um movimento positivo do eixo 2 leva o
eixo 2 para −80°: o tubo sai do polo e desce em direção ao equador **pelo lado do meridiano em
que o contrapeso continua para baixo**. Se foi para o outro lado, ajuste `reversed = true` em
`[axes.dec]`.

Volte a montagem à home manualmente (ou com `jog` negativo) ao terminar.

## 3. Primeira noite

1. Coloque a montagem na home (polo, contrapeso para baixo) **antes** de ligar.
2. `sudo systemctl start skywander`. Sem park gravado e com `startup.mode = "assume_home"`,
   a posição é considerada a home.
3. Faça goto para uma estrela brilhante e centralize com o gamepad ou com o Stellarium.
4. Faça **sync** nessa estrela (Stellarium: *Sync*; LX200 `:CM#`; INDI *Sync*; Alpaca
   `SyncToCoordinates`).
5. Ao terminar, **estacione** (botão de park no GPIO 21, ou park em qualquer cliente). A posição
   fica gravada e, no próximo boot, é restaurada: não é preciso voltar para a home.

### Alinhamento com várias estrelas

Para aplicar o modelo de apontamento (correção de erros de montagem) em todos os gotos:

1. Inicie uma sessão com N estrelas (2 a 9): LX200 `:A3#` (`:A2#` a `:A9#`); INDI
   `ALIGN_STARS → STARS` = N e depois `ALIGN_ACTION → START`; Alpaca `PUT action` com
   `Action=Align.Start` e `Parameters=N`.
2. Para cada estrela: faça goto, centralize no ocular/câmera (gamepad ou cliente) e registre-a:
   LX200 `:A+#`; INDI `ALIGN_ACTION → ADD`; Alpaca `Action=Align.AddStar`.
3. Ao registrar a última estrela o modelo é ajustado e **gravado automaticamente**; acompanhe o
   progresso e o RMS em `ALIGN_STATUS` (INDI), ex.: `2/3 stars` e `4.2 arcsec`.
4. Para descartar o modelo e voltar ao apontamento sem correção: LX200 `:AC#`; INDI
   `ALIGN_ACTION → CLEAR`; Alpaca `Action=Align.Clear`.

No LX200 a resposta é `1` (aceito) ou `0` (recusado, por exemplo número de estrelas inválido ou
nenhuma sessão ativa). No Alpaca, ação desconhecida retorna o erro 0x40C e número de estrelas
inválido retorna 0x401; `supportedactions` lista as três ações.

Se a montagem for movida à mão ou desligada sem park (o serviço então inicia sem confiar na
posição e recusa goto), coloque-a na home e use *Reset at home*
(INDI `TELESCOPE_HOME → SET`, LX200 `:hF#`) ou faça um sync.

## 4. Conferências rápidas

- `journalctl -u skywander -f` mostra o log do serviço.
- `stepper thread runs without real-time priority` no log: o serviço não tem `CAP_SYS_NICE`;
  rode o `deploy.sh` de novo.
- Limites padrão: horizonte −10°, ultrapassagem do meridiano 15° para cada lado
  (`[limits]` no config). Ao atingir um limite o tracking para e o motivo aparece em
  `last_error` (Alpaca/INDI mostram como erro).
