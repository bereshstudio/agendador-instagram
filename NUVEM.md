# Agendador na nuvem (GitHub Actions + Google Drive)

Com o **modo nuvem** ligado, o PC não precisa ficar ligado na hora do post.

- Você continua criando os posts no painel de sempre (`INICIAR.bat`).
- O painel grava a fila em `nuvem/fila.json`, dentro desta pasta, que já fica no Google Drive.
  As mídias já ficam em `midia/`.
- A cada 10 minutos o GitHub roda o robô (`publicar_nuvem.py`). Ele lê a fila no Drive,
  publica o que já venceu e grava o resultado em `nuvem/resultados.json`.
- Quando você abre o painel, ele lê esse resultado e mostra *Publicado* / *Erro*, com o histórico (☁).

```
 PC (painel) ──grava fila + mídias──▶ Google Drive ◀──lê e publica── GitHub (a cada 10 min)
             ◀──────── resultado ─────────┘
```

> O PC só precisa estar ligado quando você **cria ou edita** um post, e ficar ligado
> até o Google Drive terminar de enviar as mídias. Depois pode desligar.

---

## Passo 1 — Conta de serviço do Google (cerca de 10 min, grátis)

É um "usuário robô" que o GitHub usa para ler a pasta do Drive.

1. Acesse **https://console.cloud.google.com** e crie um projeto (ex.: *agendador-instagram*).
2. No menu, vá em **APIs e serviços > Biblioteca**, procure **Google Drive API** e clique em **Ativar**.
3. Vá em **IAM e administrador > Contas de serviço > Criar conta de serviço**.
   Dê um nome (ex.: *robo-agendador*), conclua e pule as permissões opcionais.
4. Abra a conta criada, vá na aba **Chaves > Adicionar chave > Criar nova chave > JSON**.
   Um arquivo `.json` será baixado. **Guarde-o com cuidado**: ele dá acesso à pasta.
5. Copie o e-mail da conta de serviço (termina em `@...iam.gserviceaccount.com`).
6. No Google Drive, abra a pasta **AGENDADOR INSTAGRAM**
   (https://drive.google.com/drive/folders/1Yfb9PiJdQC5HX9XR7OdwTP-Lg4hIMO8f),
   clique em **Compartilhar**, cole o e-mail da conta de serviço como **Editor** e
   desmarque "Notificar pessoas".

## Passo 2 — Repositório no GitHub (cerca de 10 min, grátis)

1. Entre em **https://github.com** (crie uma conta se não tiver) e clique em **New repository**.
   - Nome: `agendador-instagram`.
   - **Public** = minutos ilimitados de GitHub Actions. Só o código fica visível. Tokens,
     posts e mídias **não** vão para o GitHub, ficam no seu Drive.
   - Se preferir **Private**: o plano grátis dá 2.000 min/mês. Troque `*/10` por `*/30` em
     `.github/workflows/publicar.yml` (a cada 30 min), senão os minutos acabam.
2. No repositório novo, clique em **uploading an existing file** e **arraste todo o conteúdo
   da pasta `_github`** (inclusive a pasta `.github`). Clique em **Commit changes**.
   - Envie só o que está em `_github`. **Nunca** envie `dados/`, `midia/`, `nuvem/` nem `.env`.
3. Vá em **Settings > Secrets and variables > Actions > New repository secret** e crie dois segredos:
   - `GOOGLE_SERVICE_ACCOUNT`: abra o `.json` do Passo 1 no Bloco de Notas, copie **tudo** e cole.
   - `DRIVE_PASTA_ID`: `1Yfb9PiJdQC5HX9XR7OdwTP-Lg4hIMO8f`

## Passo 3 — Ligar o modo nuvem

1. Abra o painel (`INICIAR.bat`) e vá em **Configurações > 4. Publicar pela nuvem > Ligar modo nuvem**.
   O painel cria a pasta `nuvem/` com os arquivos de troca.
2. Espere 1 ou 2 minutos para o Google Drive sincronizar.
3. No GitHub, abra **Actions > Publicar posts agendados > Run workflow** para rodar a primeira vez.
   Ela deve terminar com ✅. Em *Configurações* do painel vai aparecer "Última rodada da nuvem".

Pronto. A partir daí o GitHub roda sozinho a cada 10 minutos.

---

## Bom saber

- **Atraso:** o GitHub não garante o minuto exato. O post costuma sair entre 0 e 15 minutos
  depois do horário marcado.
- **Publicar agora / Tentar de novo:** com o modo nuvem, o post sai na próxima rodada.
  Para ser imediato, rode **Actions > Run workflow** no GitHub.
- **Mídia ainda subindo:** se o Drive não terminou de enviar as mídias, a nuvem espera até
  60 minutos depois do horário. Depois disso, marca *Erro*.
- **Post duplicado:** a nuvem marca o post como "publicando" no Drive antes de enviar. Se uma
  rodada cair no meio, o post vira *Erro* com aviso, em vez de sair duas vezes.
- **Tokens:** o painel manda o token do Instagram/Threads e o Cloudinary para a nuvem pelo
  `nuvem/fila.json` (fica só no seu Drive, igual ao banco `dados/`). A nuvem renova o token
  toda semana e devolve o novo para o painel. Não precisa abrir o painel para isso.
- **Voltar a publicar pelo PC:** *Configurações > Desligar*. A fila da nuvem é esvaziada.
- **Atualizou o código?** Envie de novo os arquivos alterados para o GitHub
  (a pasta `_github` precisa ser atualizada junto; peça ao Claude).
- **Erro na rodada:** abra **Actions** no GitHub e clique na execução com ❌ para ver o motivo.
  Os mais comuns: pasta não compartilhada com a conta de serviço, ou segredo colado incompleto.
