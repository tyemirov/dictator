import unittest

from dictator.speech.v1 import alignment_pb2, common_pb2, subtitle_pb2, transcription_pb2, voice_pb2


class SpeechProtoContractTests(unittest.TestCase):
    def test_the_engines_keep_their_values_and_value_one_is_retired(self) -> None:
        self.assertEqual(voice_pb2.SYNTHESIS_ENGINE_SILERO_RU, 2)
        self.assertEqual(voice_pb2.SYNTHESIS_ENGINE_HIGGS_TTS3, 3)
        self.assertEqual(voice_pb2.SYNTHESIS_ENGINE_POCKET_TTS, 4)
        self.assertNotIn(1, voice_pb2.SynthesisEngine.values())

    def test_synthesis_options_survive_serialization(self) -> None:
        request = voice_pb2.SynthesizeSpeechRequest(
            preset_speaker="baya", text_format=voice_pb2.SYNTHESIS_TEXT_FORMAT_SSML,
        )
        self.assertEqual(voice_pb2.SynthesizeSpeechRequest.FromString(request.SerializeToString()), request)

    def test_input_audio_usage_survives_serialization(self) -> None:
        usage = common_pb2.InputAudioUsage(sample_count=32001, sample_rate_hz=16000)
        for response_type in (
            transcription_pb2.TranscribeResponse,
            transcription_pb2.GetTranscribeJobResponse,
            alignment_pb2.AlignTranscriptResponse,
            alignment_pb2.GetAlignTranscriptJobResponse,
            transcription_pb2.GetDiarizeAudioJobResponse,
            subtitle_pb2.RenderSubtitlesResponse,
            subtitle_pb2.GetRenderSubtitlesJobResponse,
            voice_pb2.ExtractReferenceSampleResponse,
            voice_pb2.GetExtractReferenceSampleJobResponse,
        ):
            with self.subTest(response=response_type.__name__):
                response = response_type(input_audio_usage=usage)
                decoded = response_type.FromString(response.SerializeToString())
                self.assertEqual(decoded.input_audio_usage, usage)
