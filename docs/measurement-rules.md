# Regras de medição

## Requisitos conhecidos

- Elegibilidade.
- Períodos de medição.
- Horas superiores a 0,1.
- Estornos e reversões.
- Exclusão de registros relacionados a embarques.

## Estado do código

O cálculo permanece bloqueado até que as regras detalhadas sejam aprovadas. Nenhuma medição é calculada nesta versão.

## Decisões necessárias

- Quais campos e fontes definem elegibilidade.
- Limites e timezone do período.
- Granularidade da regra de horas superiores a 0,1.
- Tratamento de estornos parciais e reversões encadeadas.
- Como detectar embarques e quando excluir os registros.
- Precisão e arredondamento de HH.
- Casos de referência anonimizados com resultado esperado.
